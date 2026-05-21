# Web Scraping Task: Article Extraction

## Instruction
Scrape the target URL and extract structured article metadata.

## Parameters
- **URL**: https://example.com/blog
- **Fields to extract**: title, author, date, summary

## Expected Output
- JSON array of articles with structured fields
- Each article: `{title, author, date, summary}`
- Save results to `workspace/output.json`

## Notes
- Respect rate limits and robots.txt
- Handle pagination if present
- Use cheap-first routing (mimo-free → openai → anthropic)