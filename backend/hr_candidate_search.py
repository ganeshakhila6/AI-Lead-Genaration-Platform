"""Job-description-driven search for public LinkedIn-indexed profiles."""

import json
import logging
import os
import re
import time
from urllib.parse import urlsplit

import requests
from openai import OpenAI, OpenAIError


logger = logging.getLogger(__name__)
RESULTS_PER_QUERY = 10
MIN_MATCH_SCORE = 50
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
EXPERIENCE_RANGES = {
    "0-2": (0, 2),
    "3-5": (3, 5),
    "6-10": (6, 10),
    "10+": (10, 50),
}


class CandidateSearchConfigurationError(Exception):
    pass


class CandidateSearchProviderError(Exception):
    pass


def _client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise CandidateSearchConfigurationError(
            "Set OPENAI_API_KEY to analyze and rank candidate profiles."
        )
    base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    options = {"api_key": api_key}
    if base_url:
        options["base_url"] = base_url
    return OpenAI(**options)


def _json_completion(client: OpenAI, prompt: str) -> dict:
    try:
        response = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", OPENAI_MODEL),
            messages=[
                {
                    "role": "system",
                    "content": "Return the requested information as valid JSON only.",
                },
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            max_tokens=1800,
        )
    except OpenAIError as error:
        logger.exception("OpenAI candidate search request failed")
        status = getattr(error, "status_code", None)
        code = getattr(error, "code", None)
        error_type = type(error).__name__
        if error_type == "APITimeoutError":
            message = "OpenAI timed out while processing the candidate search. Retry the search."
        elif error_type == "APIConnectionError":
            message = "The backend could not reach OpenAI. Check the server's internet connection and proxy settings."
        elif status == 401 or code == "invalid_api_key":
            message = "OpenAI rejected the configured API key. Check OPENAI_API_KEY in the backend .env."
        elif status == 403:
            message = "The configured OpenAI account does not have access to this model."
        elif status == 404 or code == "model_not_found":
            message = "The configured OpenAI model was not found. Check OPENAI_MODEL in the backend .env."
        elif status == 429 and code == "insufficient_quota":
            message = "The OpenAI account has no available API quota. Check its billing and usage limits."
        elif status == 429:
            message = "OpenAI rate limited the candidate search. Wait briefly and retry."
        else:
            status_label = f" (HTTP {status})" if status else ""
            code_label = f", error code {code}" if code else ""
            message = (
                f"OpenAI could not process the candidate search{status_label}{code_label}. "
                "Check backend connectivity and OpenAI settings."
            )
        raise CandidateSearchProviderError(message) from error

    content = response.choices[0].message.content
    try:
        result = json.loads(content or "")
    except json.JSONDecodeError as error:
        raise CandidateSearchProviderError(
            "OpenAI returned an invalid candidate-search response."
        ) from error
    if not isinstance(result, dict):
        raise CandidateSearchProviderError(
            "OpenAI returned an invalid candidate-search response."
        )
    return result


def _analyze_job_description(client: OpenAI, description: str) -> dict:
    prompt = f"""
Analyze this job description for candidate sourcing. Use only role-related
requirements; do not infer or evaluate protected personal characteristics.
Return a JSON object with:
- "keywords": 8-10 job titles or skills as a comma-separated string
- "role": concise role title
- "role_alt": 2-3 alternative titles as a comma-separated string
- "seniority": junior, mid, senior, lead, or another concise level
- "exp_min": minimum years required as an integer, or 0 if unspecified
- "exp_max": maximum years required as an integer, or 20 if unspecified

Job description:
{description}
"""
    result = _json_completion(client, prompt)
    keywords = result.get("keywords", "")
    if isinstance(keywords, list):
        keywords = ", ".join(str(item) for item in keywords if item)
    return {
        "keywords": str(keywords),
        "role": str(result.get("role") or "Professional"),
        "role_alt": str(result.get("role_alt") or ""),
        "seniority": str(result.get("seniority") or "any"),
        "exp_min": _experience_value(result.get("exp_min"), 0),
        "exp_max": _experience_value(result.get("exp_max"), 20),
    }


def _experience_value(value, default: int) -> int:
    try:
        return max(0, min(50, int(value)))
    except (TypeError, ValueError):
        return default


def _score_value(value) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 0


def _is_open_to_work(profile: dict) -> bool:
    """Require explicit Open to Work evidence in LinkedIn's indexed result."""
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    return bool(
        re.search(
            r"#?open\s*to\s*work|#?opentowork",
            evidence,
            flags=re.IGNORECASE,
        )
    )


def _matches_location(profile: dict, location: str) -> bool:
    if not location:
        return True
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    return location.casefold() in evidence.casefold()


def _profile_experience_years(profile: dict) -> set[int]:
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    after_experience = {
        int(match.group(1))
        for match in re.finditer(
            r"\b(\d{1,2})\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience\b",
            evidence,
            flags=re.IGNORECASE,
        )
    }
    after_label = {
        int(match.group(1))
        for match in re.finditer(
            r"\bexperience\s*:?\s*(\d{1,2})\+?\s*(?:years?|yrs?)\b",
            evidence,
            flags=re.IGNORECASE,
        )
    }
    return after_experience | after_label


def _candidate_queries(job: dict, location: str) -> list[str]:
    keywords = [item.strip() for item in job["keywords"].split(",") if item.strip()]
    primary_keywords = " ".join(keywords[:4]) or job["role"]
    secondary_keywords = " ".join(keywords[4:8])
    alternate_titles = [
        title.strip() for title in job["role_alt"].split(",") if title.strip()
    ]
    alternate_query = " OR ".join(
        f'"{title}"' for title in alternate_titles[:3]
    ) or f'"{job["role"]}"'
    location_query = f'"{location}"' if location else ""
    open_to_work = '("Open to Work" OR "#OpenToWork" OR "opentowork")'
    queries = [
        f'site:linkedin.com/in/ "{job["role"]}" {location_query} {open_to_work}',
        f"site:linkedin.com/in/ ({alternate_query}) {location_query} {open_to_work}",
        f"site:linkedin.com/in/ {primary_keywords} {location_query} {open_to_work}",
        (
            f"site:linkedin.com/in/ {secondary_keywords} "
            f"{location_query} {open_to_work}"
        )
        if secondary_keywords
        else "",
        (
            f'site:linkedin.com/in/ ("{job["seniority"]}") '
            f'"{job["role"]}" {location_query} {open_to_work}'
        ),
        (
            f'site:linkedin.com/in/ ("senior" OR "lead" OR "staff" OR "principal") '
            f"{primary_keywords} {location_query} {open_to_work}"
        ),
    ]
    return [query.strip() for query in queries if query.strip()]


def _search_profiles(queries: list[str], serper_api_key: str) -> list[dict]:
    profiles = []
    seen_urls = set()

    for query_index, query in enumerate(queries, start=1):
        try:
            response = requests.post(
                "https://google.serper.dev/search",
                headers={
                    "X-API-KEY": serper_api_key,
                    "Content-Type": "application/json",
                },
                json={"q": query, "num": RESULTS_PER_QUERY},
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            logger.exception("Serper candidate search query %d failed", query_index)
            raise CandidateSearchProviderError(
                "LinkedIn-indexed profile search failed. Check Serper access and retry."
            ) from error

        for item in payload.get("organic", []):
            parsed_url = urlsplit(item.get("link", ""))
            if (
                parsed_url.hostname not in {"linkedin.com", "www.linkedin.com"}
                or not parsed_url.path.startswith("/in/")
            ):
                continue
            profile_url = f"https://www.linkedin.com{parsed_url.path.rstrip('/')}"
            if profile_url in seen_urls:
                continue

            title = str(item.get("title") or "").strip()
            name = title.split(" - ", 1)[0].split(" | ", 1)[0].strip()
            if not name:
                continue
            profiles.append(
                {
                    "Name": name,
                    "Source": "LinkedIn",
                    "Company": "",
                    "Title": title,
                    "Snippet": str(item.get("snippet") or ""),
                    "URL": profile_url,
                }
            )
            seen_urls.add(profile_url)

        if query_index < len(queries):
            time.sleep(0.3)

    return profiles


def _rank_profiles(
    client: OpenAI,
    description: str,
    profiles: list[dict],
    job: dict,
    location: str,
    experience_range: str = "any",
) -> list[dict]:
    if not profiles:
        return []

    location_rule = (
        f"Candidates must be located in {location}."
        if location
        else "Do not apply a location restriction."
    )
    experience_rule = (
        f"Only include candidates with explicit title/snippet evidence of "
        f"{experience_range} years of experience."
        if experience_range != "any"
        else "Respect the job description experience requirement when stated."
    )
    prompt = f"""
Evaluate each candidate only against job-related evidence in their search-result
title and snippet. Do not infer protected characteristics or use them in scoring.
This is decision support for human review, not an automated hiring decision.

Rules:
- {location_rule}
- {experience_rule}
- Candidate title or snippet must explicitly show "Open to Work", "#OpenToWork",
  or "opentowork". Do not infer availability from the search query.
- Check the job description's experience requirements where evidence exists.
- Score role and skill relevance from 0 to 100. Do not invent missing evidence.
- Mark "Shortlisted" true only when the profile has job-related evidence and
  score >= {MIN_MATCH_SCORE}; this label is a review aid, not a hiring decision.
- Return only candidates whose Name exactly matches one in the supplied list.

Return JSON with "ranked_candidates": a list of objects containing "Name",
"Score" (integer), "Reasoning" (short evidence-based explanation),
"ExperienceYears" (integer from the supplied title/snippet, or null if not
explicitly stated), and "Shortlisted" (boolean).

Job description:
{description}

Experience range: {experience_range if experience_range != "any" else f'{job["exp_min"]} to {job["exp_max"]} years when stated'}.
Location filter: {location or "not specified"}.
Candidates:
{json.dumps(profiles, ensure_ascii=True)}
"""
    result = _json_completion(client, prompt)
    profiles_by_name = {
        profile["Name"].casefold(): profile for profile in profiles
    }
    ranked = []
    for candidate in result.get("ranked_candidates", []):
        if not isinstance(candidate, dict):
            continue
        name = str(candidate.get("Name") or "").strip()
        profile = profiles_by_name.get(name.casefold())
        if profile is None:
            continue
        score = _score_value(candidate.get("Score"))
        raw_experience = candidate.get("ExperienceYears")
        try:
            experience_years = int(raw_experience)
        except (TypeError, ValueError):
            experience_years = None
        evidence_years = _profile_experience_years(profile)
        if experience_years not in evidence_years:
            experience_years = None
        if experience_range != "any":
            minimum, maximum = EXPERIENCE_RANGES[experience_range]
            if experience_years is None or not minimum <= experience_years <= maximum:
                continue
        ranked.append(
            {
                **profile,
                "Score": min(score, 100),
                "ExperienceYears": experience_years,
                "Reasoning": str(candidate.get("Reasoning") or ""),
                "Shortlisted": bool(candidate.get("Shortlisted"))
                and score >= MIN_MATCH_SCORE,
                "Profile URL": profile["URL"],
            }
        )
    return sorted(ranked, key=lambda candidate: candidate["Score"], reverse=True)


def search_candidates(
    description: str,
    location: str = "",
    experience_range: str = "any",
) -> dict:
    """Analyze a JD, find public LinkedIn-indexed profiles, and rank matches."""
    serper_api_key = os.getenv("SERPER_API_KEY", "").strip()
    if not serper_api_key:
        raise CandidateSearchConfigurationError(
            "Set SERPER_API_KEY to search LinkedIn-indexed public profiles."
        )

    client = _client()
    job = _analyze_job_description(client, description)
    location = location.strip()
    if experience_range != "any":
        job["exp_min"], job["exp_max"] = EXPERIENCE_RANGES[experience_range]
    queries = _candidate_queries(job, location)
    profiles = [
        profile
        for profile in _search_profiles(queries, serper_api_key)
        if _is_open_to_work(profile) and _matches_location(profile, location)
    ]
    ranked = _rank_profiles(
        client,
        description,
        profiles,
        job,
        location,
        experience_range=experience_range,
    )
    if experience_range != "any":
        eligible_urls = {candidate["URL"] for candidate in ranked}
        profiles = [profile for profile in profiles if profile["URL"] in eligible_urls]
    shortlisted = [
        candidate
        for candidate in ranked
        if candidate["Shortlisted"]
    ]

    return {
        "jd_info": {
            **job,
            "location": location,
            "experience_range": experience_range,
        },
        "linkedin": {
            "all_candidates": profiles,
            "ranked_candidates": ranked,
            "shortlisted": shortlisted,
            "stats": {
                "profiles_found": len(profiles),
                "profiles_ranked": len(ranked),
                "profiles_shortlisted": len(shortlisted),
                "queries_run": len(queries),
            },
        },
    }
