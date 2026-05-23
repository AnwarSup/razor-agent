---
name: web-scraping
description: Extract and parse data from websites using HTTP requests and HTML parsing
triggers: [scrape, scraping, extract data from website, web scrape, crawl, spider, extract from url, fetch webpage]
tags: [web, scraping, data-extraction, http, html, parsing]
category: data-collection
---

# Web Scraping Skill

## Purpose
Extract structured data from websites and web pages.

## Approach
1. **Fetch** the target URL using `httpx` or `requests`
2. **Parse** HTML with `BeautifulSoup` or `lxml`
3. **Extract** the relevant data elements (text, links, tables, images)
4. **Structure** the output as JSON, CSV, or DataFrame

## Key Considerations
- Always check `robots.txt` before scraping
- Respect rate limits — add delays between requests
- Use proper User-Agent headers
- Handle pagination for multi-page extraction
- Consider using APIs if available (often more reliable than scraping)

## Example Pattern
```python
import httpx
from bs4 import BeautifulSoup

response = httpx.get(url, follow_redirects=True)
soup = BeautifulSoup(response.text, "html.parser")
items = soup.select(".target-class")
data = [{"text": item.get_text(strip=True)} for item in items]
```

## Error Handling
- Retry on 5xx errors with exponential backoff
- Handle 403/401 gracefully (may need auth headers)
- Validate extracted data before downstream use
