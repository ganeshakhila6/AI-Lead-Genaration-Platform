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
RESULTS_PER_QUERY = 20
RANKING_BATCH_SIZE = 20
MAX_PROFILES_TO_RANK = 80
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
            max_tokens=3000,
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


def _matches_location_evidence(
    profile: dict,
    requested_location: str,
    current_location: str,
    quoted_evidence: str,
) -> bool:
    """Accept a city only when the model's current-location claim is source-backed."""
    if not requested_location:
        return True
    requested = requested_location.casefold().strip()
    current = current_location.casefold().strip()
    quote = quoted_evidence.casefold().strip()
    source = f"{profile.get('Title', '')} {profile.get('Snippet', '')}".casefold()
    return bool(
        requested
        and requested in current
        and requested in quote
        and quote in source
        and current in source
        and _has_current_location_context(source, requested)
    )


def _has_current_location_context(source: str, location: str) -> bool:
    education_terms = re.compile(
        r"\b(university|college|school|institute|academy|campus|graduated|studied|alumni)\b",
        flags=re.IGNORECASE,
    )
    for segment in re.split(r"[.!?|\n•]+", source):
        if location not in segment:
            continue
        if education_terms.search(segment) and not re.search(
            r"\b(based in|located in|current location)\b|\blocation\s*:",
            segment,
            flags=re.IGNORECASE,
        ):
            continue
        return True
    return False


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
        f'site:linkedin.com/in/ "{job["role"]}" {location_query}',
        f"site:linkedin.com/in/ ({alternate_query}) {location_query}",
        f"site:linkedin.com/in/ {primary_keywords} {location_query}",
        (
            f"site:linkedin.com/in/ {secondary_keywords} "
            f"{location_query}"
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
    return list(dict.fromkeys(query.strip() for query in queries if query.strip()))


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

    ranked = []
    for batch_start in range(0, len(profiles), RANKING_BATCH_SIZE):
        batch = profiles[batch_start : batch_start + RANKING_BATCH_SIZE]
        profiles_by_id = {
            f"profile-{batch_start + index}": profile
            for index, profile in enumerate(batch)
        }
        candidate_input = [
            {"ProfileID": profile_id, **profile}
            for profile_id, profile in profiles_by_id.items()
        ]
        prompt = f"""
Review each public LinkedIn search result using only its supplied title and
snippet. Do not infer protected characteristics. This is decision support for
human review, not an automated hiring decision.

Return every profile that satisfies the filters below, even if its match score
is low. Do not return the same ProfileID more than once. Never invent evidence.

Availability filter: include only profiles whose supplied title or snippet
explicitly contains Open to Work, #OpenToWork, or opentowork.
Requested city: {location or "none"}.
When a city is requested, include a profile only when the supplied text clearly
identifies that city as the candidate's current location. Do not count a city
mentioned only as a school, university, employer, past job, or other entity.
Return CurrentLocation and LocationEvidence, where LocationEvidence is an exact
quote from the title or snippet that supports the candidate's current location.
If the text shows a different country or city, exclude the profile.

Experience filter: {experience_range}.
If it is not "any", include only profiles with explicit experience years in
that range. For "any", report ExperienceYears only if the text states the
number directly. Do not infer years from titles, degrees, or dates.

Score role and skill relevance from 0 to 100 using the job description. Mark
Shortlisted true only if role evidence is present and score >= {MIN_MATCH_SCORE}.

Return JSON with "ranked_candidates": objects containing ProfileID, Score,
Reasoning, Shortlisted, ExperienceYears (integer or null), CurrentLocation,
and LocationEvidence. Use the exact ProfileID from the supplied records.

Job description:
{description}

Experience range details: {experience_range if experience_range != "any" else f'{job["exp_min"]} to {job["exp_max"]} years if stated in the job description'}.
Candidates:
{json.dumps(candidate_input, ensure_ascii=True)}
"""
        result = _json_completion(client, prompt)
        for candidate in result.get("ranked_candidates", []):
            if not isinstance(candidate, dict):
                continue
            profile_id = str(candidate.get("ProfileID") or "")
            profile = profiles_by_id.get(profile_id)
            if profile is None:
                continue

            current_location = str(candidate.get("CurrentLocation") or "").strip()
            location_evidence = str(candidate.get("LocationEvidence") or "").strip()
            if not _matches_location_evidence(
                profile, location, current_location, location_evidence
            ):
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
                    "Score": score,
                    "ExperienceYears": experience_years,
                    "Location": current_location or location,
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
        if _is_open_to_work(profile)
    ][:MAX_PROFILES_TO_RANK]
    ranked = _rank_profiles(
        client,
        description,
        profiles,
        job,
        location,
        experience_range=experience_range,
    )
    if location or experience_range != "any":
        ranked_by_url = {candidate["URL"]: candidate for candidate in ranked}
        profiles = [
            {**profile, "Location": ranked_by_url[profile["URL"]]["Location"]}
            for profile in profiles
            if profile["URL"] in ranked_by_url
        ]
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
