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
# Serper's free tier rejects larger result pages and exact phrase / Boolean
# operators. Keep each request within the supported page size and use plain
# keywords; the ranking stage applies the precise availability/location filters.
RESULTS_PER_QUERY = 10
PAGINATED_QUERY_COUNT = 4
SERPER_PAGES_PER_QUERY = 2
RANKING_BATCH_SIZE = 20
MAX_PROFILES_TO_RANK = 80
MIN_MATCH_SCORE = 80
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
EXPERIENCE_RANGES = {
    "0-2": (0, 2),
    "3-5": (3, 5),
    "6-10": (6, 10),
    "10+": (10, 50),
}
INDUSTRY_SEARCH_TERMS = {
    "IT & Software": (
        "software", "information technology", "technology", "developer",
        "cloud computing", "cybersecurity", "data engineering",
    ),
    "Healthcare": (
        "healthcare", "health care", "hospital", "medical", "clinical",
        "pharma", "pharmaceutical", "health system", "nursing",
    ),
    "Banking & Finance": (
        "banking", "financial services", "finance", "fintech", "insurance",
        "investment", "payments", "credit", "JPMorgan", "HDFC Bank", "ICICI Bank",
    ),
    "Education": (
        "education", "university", "college", "school", "edtech", "academic",
    ),
    "Manufacturing": (
        "manufacturing", "industrial", "automotive", "production", "factory",
        "semiconductor", "aerospace", "supply chain",
    ),
    "Retail & E-commerce": (
        "retail", "ecommerce", "e-commerce", "marketplace", "consumer goods",
        "merchandising",
    ),
    "Telecommunications": (
        "telecommunications", "telecom", "wireless", "network operator",
        "mobile network",
    ),
    "Consulting": (
        "consulting", "consultant", "advisory", "professional services",
        "management consulting",
    ),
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


def _matches_location_evidence(profile: dict, requested_location: str) -> bool:
    """Match a city from indexed source text instead of relying on model output."""
    if not requested_location:
        return True
    requested = requested_location.casefold().strip()
    source = f"{profile.get('Title', '')} {profile.get('Snippet', '')}".casefold()
    return bool(
        requested
        and re.search(rf"\b{re.escape(requested)}\b", source)
        and _has_current_location_context(source, requested)
    )


def _matches_industry(profile: dict, industry: str) -> bool:
    """Require industry evidence in the indexed profile text when selected."""
    terms = INDUSTRY_SEARCH_TERMS.get(industry)
    if not terms:
        return True
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    return any(
        re.search(rf"(?<!\w){re.escape(term)}(?!\w)", evidence, re.IGNORECASE)
        for term in terms
    )


def _has_current_location_context(source: str, location: str) -> bool:
    education_terms = re.compile(
        r"\b(university|college|school|institute|academy|campus|graduated|studied|alumni)\b",
        flags=re.IGNORECASE,
    )
    location_marker = re.compile(
        rf"\b(?:based in|located in|current location(?:\s+is)?)\s*:?[\s]+{re.escape(location)}\b|"
        rf"\blocation\s*:\s*{re.escape(location)}\b",
        flags=re.IGNORECASE,
    )
    # LinkedIn commonly separates current location from education with middots.
    for segment in re.split(r"[.!?|\n\u2022\u00b7]+|\s+[\u2013\u2014]\s+", source):
        if location not in segment:
            continue
        if education_terms.search(segment) and not location_marker.search(segment):
            continue
        return True
    return False


def _profile_experience_years(profile: dict) -> set[int]:
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    years = {
        int(match.group(1))
        for match in re.finditer(
            r"\b(\d{1,2})\s+(?:years?|yrs?)(?:\s+of)?\s+"
            r"(?:(?:IT|professional|overall|total|work|career|industry)\s+)?experience\b"
            r"(?!\s+in\b)",
            evidence,
            flags=re.IGNORECASE,
        )
    }
    years.update(
        int(match.group(1))
        for match in re.finditer(
            r"\bexperience\s*:?\s*(\d{1,2})\s*(?:years?|yrs?)\b",
            evidence,
            flags=re.IGNORECASE,
        )
    )
    for match in re.finditer(
        r"\b(\d{1,2})\s*(?:-|\u2013|to)\s*(\d{1,2})\s*"
        r"(?:years?|yrs?)(?:\s+of)?\s+(?:(?:IT|professional|overall|total|work|career|industry)\s+)?experience\b"
        r"(?!\s+in\b)",
        evidence,
        flags=re.IGNORECASE,
    ):
        lower, upper = (int(value) for value in match.groups())
        if lower <= upper <= 50:
            years.update(range(lower, upper + 1))
    return {year for year in years if 0 <= year <= 50}


def _profile_experience_minimums(profile: dict) -> set[int]:
    """Return lower bounds such as 6+ years; these are not exact bounded values."""
    evidence = f"{profile.get('Title', '')} {profile.get('Snippet', '')}"
    minimums = {
        int(match.group(1))
        for match in re.finditer(
            r"\b(\d{1,2})\+\s*(?:years?|yrs?)(?:\s+of)?\s+"
            r"(?:(?:IT|professional|overall|total|work|career|industry)\s+)?experience\b"
            r"(?!\s+in\b)",
            evidence,
            flags=re.IGNORECASE,
        )
    }
    minimums.update(
        int(match.group(1))
        for match in re.finditer(
            r"\b(\d{1,2})\+\s*exp\s+years?\s+of\s+"
            r"(?:(?:IT|professional|overall|total|work|career|industry)\s+)?experience\b",
            evidence,
            flags=re.IGNORECASE,
        )
    )
    return {year for year in minimums if 0 <= year <= 50}


def _profile_experience_display(profile: dict, experience_range: str) -> tuple[int | None, bool]:
    exact_years = _profile_experience_years(profile)
    if len(exact_years) == 1:
        return next(iter(exact_years)), False
    if experience_range in {"any", "10+"}:
        eligible_minimums = [
            year
            for year in _profile_experience_minimums(profile)
            if experience_range == "any" or year >= 10
        ]
        if eligible_minimums:
            return min(eligible_minimums), True
    return None, False


def _candidate_queries(
    job: dict,
    location: str,
    experience_range: str = "any",
    industry: str = "",
) -> list[str]:
    keywords = [item.strip() for item in job["keywords"].split(",") if item.strip()]
    alternate_titles = [
        title.strip() for title in job["role_alt"].split(",") if title.strip()
    ]
    location_query = location.strip()
    role = job["role"].strip()
    industry_terms = INDUSTRY_SEARCH_TERMS.get(industry, ())
    query_parts = []
    if industry_terms:
        lead_industry_term = industry_terms[0]
        query_parts.extend(
            f"{role} {location_query} {term}" for term in industry_terms[:2]
        )
        if experience_range != "any":
            minimum, maximum = EXPERIENCE_RANGES[experience_range]
            if experience_range == "10+":
                experience_terms = (10, 15, 20)
            else:
                experience_terms = (minimum, (minimum + maximum) // 2, maximum)
            query_parts.extend(
                f"{role} {location_query} {years} years experience {lead_industry_term}"
                for years in dict.fromkeys(experience_terms)
            )
            query_parts.extend(
                f"{title} {location_query} {lead_industry_term}"
                for title in alternate_titles[:1]
            )
            query_parts.extend(
                f"{keyword} {location_query} {lead_industry_term}"
                for keyword in keywords[:2]
            )
        else:
            query_parts.extend(
                f"{title} {location_query} {lead_industry_term}"
                for title in alternate_titles[:3]
            )
            query_parts.extend(
                f"{keyword} {location_query} {lead_industry_term}"
                for keyword in keywords[:3]
            )
        query_parts.append(f"{location_query} {lead_industry_term}")
    else:
        query_parts = [f"{role} {location_query}"]
        if experience_range != "any":
            minimum, maximum = EXPERIENCE_RANGES[experience_range]
            if experience_range == "10+":
                experience_terms = (10, 15, 20)
            else:
                experience_terms = (minimum, (minimum + maximum) // 2, maximum)
            query_parts.extend(
                f"{role} {location_query} {years} years experience"
                for years in dict.fromkeys(experience_terms)
            )
            query_parts.extend(
                f"{title} {location_query}" for title in alternate_titles[:1]
            )
            query_parts.extend(
                f"{keyword} {location_query}" for keyword in keywords[:2]
            )
        else:
            query_parts.extend(
                f"{title} {location_query}" for title in alternate_titles[:3]
            )
            query_parts.extend(
                f"{keyword} {location_query}" for keyword in keywords[:3]
            )
        query_parts.append(location_query if location_query else role)

    queries = []
    for part in query_parts:
        query = " ".join(f"site:linkedin.com/in/ {part}".split())
        if query not in queries:
            queries.append(query)
        if len(queries) == 10:
            break
    return queries


def _search_profiles(
    queries: list[str], serper_api_key: str
) -> tuple[list[dict], dict[str, int]]:
    profiles = []
    seen_urls = set()
    successful_queries = 0
    attempted_queries = 0
    last_provider_message = "LinkedIn-indexed profile search failed. Check Serper access and retry."

    for query_index, query in enumerate(queries, start=1):
        pages = (
            SERPER_PAGES_PER_QUERY
            if query_index <= PAGINATED_QUERY_COUNT
            else 1
        )
        for page in range(1, pages + 1):
            attempted_queries += 1
            try:
                response = requests.post(
                    "https://google.serper.dev/search",
                    headers={
                        "X-API-KEY": serper_api_key,
                        "Content-Type": "application/json",
                    },
                    json={"q": query, "num": RESULTS_PER_QUERY, "page": page},
                    timeout=15,
                )
                response.raise_for_status()
                payload = response.json()
                successful_queries += 1
            except (requests.RequestException, ValueError) as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                if status == 400:
                    try:
                        provider_message = str(error.response.json().get("message", ""))
                    except (ValueError, AttributeError):
                        provider_message = ""
                    message = (
                        "Serper rejected the search request. Queries use plain keywords "
                        "and 10 results per page; check the Serper plan if the error persists."
                    )
                    logger.warning(
                        "Serper rejected candidate query %d page %d (HTTP 400): %s",
                        query_index,
                        page,
                        provider_message or "unsupported query or request size",
                    )
                elif status in {401, 403}:
                    logger.warning("Serper credentials/access rejected (HTTP %s)", status)
                    message = "Serper rejected the configured API key or account access. Check SERPER_API_KEY and plan access."
                elif status == 429:
                    logger.warning("Serper rate limited candidate query %d page %d", query_index, page)
                    message = "Serper rate limited candidate search. Wait briefly and retry."
                else:
                    logger.warning(
                        "Serper candidate search query %d page %d failed (%s)",
                        query_index,
                        page,
                        type(error).__name__,
                    )
                    message = "LinkedIn-indexed profile search failed. Check Serper access and retry."
                last_provider_message = message
                continue

            for item in payload.get("organic", []):
                parsed_url = urlsplit(item.get("link", ""))
                hostname = (parsed_url.hostname or "").casefold().rstrip(".")
                if (
                    not (
                        hostname == "linkedin.com"
                        or hostname.endswith(".linkedin.com")
                    )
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

            if attempted_queries < len(queries) + min(
                len(queries), PAGINATED_QUERY_COUNT
            ):
                time.sleep(0.3)

    if successful_queries == 0:
        raise CandidateSearchProviderError(last_provider_message)
    return profiles, {
        "attempted": attempted_queries,
        "successful": successful_queries,
    }


def _rank_profiles(
    client: OpenAI,
    description: str,
    profiles: list[dict],
    job: dict,
    location: str,
    experience_range: str = "any",
    industry: str = "",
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

Return every supplied profile exactly once, even if its match score is low.
Do not exclude profiles based on availability, location, or experience; the
application checks those filters against the source snippets. Never invent
experience years or location details.

Target industry: {industry or "any"}.
Score role, skills, and the selected industry's relevance from 0 to 100 using
the job description and supplied text. Mark Shortlisted true only if role
evidence is present and score >= {MIN_MATCH_SCORE}.

Return JSON with "ranked_candidates" objects containing ProfileID, Score,
Reasoning, and Shortlisted. Use the exact ProfileID from the supplied records.

Job description:
{description}

Candidates:
{json.dumps(candidate_input, ensure_ascii=True)}
"""
        result = _json_completion(client, prompt)
        returned_profile_ids = set()
        for candidate in result.get("ranked_candidates", []):
            if not isinstance(candidate, dict):
                continue
            profile_id = str(candidate.get("ProfileID") or "")
            profile = profiles_by_id.get(profile_id)
            if profile is None:
                continue
            returned_profile_ids.add(profile_id)

            score = _score_value(candidate.get("Score"))
            experience_years, experience_is_minimum = _profile_experience_display(
                profile, experience_range
            )

            ranked.append(
                {
                    **profile,
                    "Score": score,
                    "ExperienceYears": experience_years,
                    "ExperienceIsMinimum": experience_is_minimum,
                    "Location": location if location else "",
                    "Reasoning": str(candidate.get("Reasoning") or ""),
                    "Shortlisted": bool(candidate.get("Shortlisted"))
                    and score >= MIN_MATCH_SCORE,
                    "Profile URL": profile["URL"],
                }
            )
        for profile_id, profile in profiles_by_id.items():
            if profile_id in returned_profile_ids:
                continue
            experience_years, experience_is_minimum = _profile_experience_display(
                profile, experience_range
            )
            ranked.append(
                {
                    **profile,
                    "Score": 0,
                    "ExperienceYears": experience_years,
                    "ExperienceIsMinimum": experience_is_minimum,
                    "Location": location if location else "",
                    "Reasoning": "No AI match score was returned; review the profile manually.",
                    "Shortlisted": False,
                    "Profile URL": profile["URL"],
                }
            )
    return sorted(ranked, key=lambda candidate: candidate["Score"], reverse=True)


def search_candidates(
    description: str,
    location: str = "",
    experience_range: str = "any",
    industry: str = "",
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
    industry = industry.strip()
    if experience_range != "any":
        job["exp_min"], job["exp_max"] = EXPERIENCE_RANGES[experience_range]
    queries = _candidate_queries(job, location, experience_range, industry)
    indexed_profiles, search_stats = _search_profiles(queries, serper_api_key)
    industry_profiles = [
        profile
        for profile in indexed_profiles
        if _matches_industry(profile, industry)
    ]
    location_profiles = [
        profile
        for profile in industry_profiles
        if _matches_location_evidence(profile, location)
    ]
    if experience_range != "any":
        minimum, maximum = EXPERIENCE_RANGES[experience_range]
        filtered_profiles = [
            profile
            for profile in location_profiles
            if any(
                minimum <= years <= maximum
                for years in _profile_experience_years(profile)
            )
            or (
                experience_range == "10+"
                and any(
                    years >= 10
                    for years in _profile_experience_minimums(profile)
                )
            )
        ]
    else:
        filtered_profiles = location_profiles

    open_to_work_profiles = [
        profile
        for profile in indexed_profiles
        if re.search(
            r"#?open\s*to\s*work|#?opentowork",
            f"{profile.get('Title', '')} {profile.get('Snippet', '')}",
            flags=re.IGNORECASE,
        )
    ]
    profiles = filtered_profiles[:MAX_PROFILES_TO_RANK]
    ranked = _rank_profiles(
        client,
        description,
        profiles,
        job,
        location,
        experience_range=experience_range,
        industry=industry,
    )
    ranked = [
        candidate for candidate in ranked if candidate["Score"] >= MIN_MATCH_SCORE
    ]
    ranked_by_url = {candidate["URL"]: candidate for candidate in ranked}
    profiles = [
        {**profile, "Location": location if location else ""}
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
            "industry": industry,
        },
        "linkedin": {
            "all_candidates": profiles,
            "ranked_candidates": ranked,
            "shortlisted": shortlisted,
            "stats": {
                "profiles_found": len(profiles),
                "profiles_indexed": len(indexed_profiles),
                "profiles_industry_matched": len(industry_profiles),
                "profiles_open_to_work": len(open_to_work_profiles),
                "profiles_location_matched": len(location_profiles),
                "profiles_experience_matched": len(filtered_profiles),
                "profiles_ranked": len(ranked),
                "profiles_shortlisted": len(shortlisted),
                "queries_run": search_stats["attempted"],
                "queries_succeeded": search_stats["successful"],
                "query_terms": len(queries),
            },
        },
    }
