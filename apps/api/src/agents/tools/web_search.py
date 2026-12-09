import asyncio

from src.core.config import Settings, get_settings


async def web_search(query: str, settings: Settings | None = None) -> str:
    normalized_query = query.strip()
    if not normalized_query:
        raise ValueError("Search query must not be empty")

    active_settings = settings or get_settings()
    if active_settings.mock_mode:
        return f"Mock search result for '{normalized_query}': no external source was queried."
    if not active_settings.tavily_api_key:
        raise ValueError("TAVILY_API_KEY is required for live web search")

    from tavily import TavilyClient

    def search() -> dict[str, object]:
        client = TavilyClient(api_key=active_settings.tavily_api_key)
        return client.search(
            query=normalized_query,
            search_depth="basic",
            max_results=5,
        )

    response = await asyncio.to_thread(search)
    raw_results = response.get("results", [])
    if not isinstance(raw_results, list):
        raise RuntimeError("Tavily returned results in an unexpected format")
    formatted_results: list[str] = []
    for result in raw_results:
        if not isinstance(result, dict):
            continue
        title = result.get("title", "Untitled result")
        url = result.get("url", "")
        content = result.get("content", "")
        formatted_results.append(
            f"Title: {title}\nURL: {url}\nSummary: {str(content)[:3000]}"
        )
    if not formatted_results:
        return f"No web results found for: {normalized_query}"
    return "\n\n".join(formatted_results)
