# Razor Web Scraper Project

Template for building web scraping workflows with Razor Agent.

## Setup

1. Load provider credentials:
   ```bash
   export $(cat providers.env | xargs)
   ```

2. Create workspace for scraped data:
   ```bash
   mkdir -p workspace
   ```

3. Run scraping task:
   ```bash
   razor run "scrape https://example.com and extract all article titles"
   ```

## Configuration

- `.razorrc.yaml` uses `agentic` mode by default for flexible web scraping
- Budget capped at $5.00/day with $2.00 per task
- Policy requires approval for destructive actions
- Network access enabled for scraping workflows

## Task Examples

See `tasks/` for predefined scraping task templates.

## Tips

- Use `razor plan "your task"` to preview execution before running
- Use `razor cut audit <file>` to compress large HTML before processing
- Check `razor savings` for cost optimization insights