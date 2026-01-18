# Polymarket Telegram Bot

A Telegram bot that parses Polymarket links, extracts market data, generates LLM-ready prompts (GPT, Gemini, Grok), and monitors markets for arbitrage opportunities.

**Note:** This bot generates prompts but does NOT call LLM APIs. The architecture is ready for LLM integration when needed.

## Features

### Market Analysis & Prompt Generation
- **URL Parsing**: Supports various Polymarket URL formats (events, markets, tracking params)
- **Data Extraction**: Fetches title, description, rules, outcomes, probabilities, volume, liquidity
- **Multi-Provider Prompts**: Generates prompts tailored for GPT, Gemini, and Grok
- **Prompt Types**: Standard (quick) and Deep Research (comprehensive) for each provider
- **Button-Based UI**: All interactions through inline keyboards, no slash commands needed

### Arbitrage Monitoring
- **Watchlist**: Monitor multiple markets continuously
- **Order Book Analysis**: Uses best ask prices or VWAP for target sizes
- **Spread Detection**: Alerts when `sum(asks) < 1.0 - threshold`
- **Anti-Spam Controls**: Cooldowns, thresholds, delta improvement, quiet hours
- **Persistent Storage**: SQLite database survives restarts

## Quick Start

### Prerequisites
- Python 3.11+
- Telegram Bot Token (from [@BotFather](https://t.me/botfather))

### Installation

```bash
# Clone the repository
git clone https://github.com/your-repo/polymarket-telegram-bot.git
cd polymarket-telegram-bot

# Create virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your bot token
```

### Running the Bot

```bash
python main.py
```

That's it! The bot will start and you can interact with it on Telegram.

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `TELEGRAM_BOT_TOKEN` | Telegram bot token (required) | - |
| `DATABASE_PATH` | SQLite database path | `data/bot.db` |
| `DEFAULT_POLL_INTERVAL_SECONDS` | Monitoring interval | `60` |
| `DEFAULT_SPREAD_THRESHOLD` | Alert threshold | `0.03` (3%) |
| `DEFAULT_TARGET_USD` | VWAP calculation size | `100` |
| `DEFAULT_COOLDOWN_MINUTES` | Alert cooldown | `30` |
| `LOG_LEVEL` | Logging level | `INFO` |

### Example .env

```env
TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
DATABASE_PATH=data/bot.db
DEFAULT_SPREAD_THRESHOLD=0.03
LOG_LEVEL=INFO
```

## Usage

### Basic Flow (Button-Based)

1. **Start**: Send `/start` or any message to see the main menu
2. **Analyze**: Send a Polymarket link or tap "Analyze Market"
3. **View Summary**: Bot shows market data with outcomes and odds
4. **Generate Prompts**: Tap "Generate GPT/Gemini/Grok Prompt"
5. **Watch Market**: Tap "Add to Watchlist" for arbitrage monitoring

### Supported URL Formats

- `polymarket.com/event/{event-slug}`
- `polymarket.com/event/{event-slug}/{market-slug}`
- `polymarket.com/market/{market-slug}`
- URLs with tracking parameters

### Prompt Generation

Each provider (GPT, Gemini, Grok) gets two prompt types:

1. **Standard Analysis**: Quick analysis prompt with key sections
2. **Deep Research**: Comprehensive research framework with historical context, stakeholder analysis, contrarian views

All prompts include:
- Structured market data
- Anti-hallucination constraints
- Required output format (TL;DR + Full Analysis)
- Clear separation of facts vs assumptions

### Watchlist & Arbitrage Alerts

Use the button interface to:
- Add/remove markets from watchlist
- Configure thresholds per-market or globally
- View current watchlist with last spreads

Alerts are sent when:
- `spread = 1.0 - sum(best_asks) >= threshold`
- Previous alert cooldown has passed OR spread improved by delta

## Project Structure

```
polymarket-telegram-bot/
├── main.py              # Entry point - run with: python main.py
├── config.py            # Configuration from env vars
├── polymarket_client.py # Polymarket API client + URL parser
├── prompt_builder.py    # Multi-provider prompt generation
├── storage.py           # SQLite persistence
├── ui.py                # Inline keyboards + FSM handlers
├── monitor.py           # Arbitrage detection + scheduler
├── requirements.txt
├── .env.example
└── README.md
```

## Arbitrage Detection

### Binary Markets (YES/NO)
```
spread = 1.0 - (YES_ask + NO_ask)
if spread >= threshold:
    alert()
```

### Multi-Outcome Markets
```
spread = 1.0 - sum(outcome_i_ask for all outcomes)
if spread >= threshold:
    alert()
```

### Alert Message Format
```
**Arbitrage Alert**

**{Market Title}**
Retrieved: 2024-01-15 14:30:00 UTC

**Type:** Complete-set (binary)

**Action:**
  Buy Yes @ $0.4500
  Buy No @ $0.4500

**Implied Spread:** 10.00%
**VWAP Spread ($100):** 9.85%

_Based on top-of-book prices_
_Before fees/slippage. Prices may change._
```

## API Integration

### Polymarket APIs
- **Gamma API** (`gamma-api.polymarket.com`): Market metadata, prices, rules
- **CLOB API** (`clob.polymarket.com`): Order book data for VWAP calculations

### LLM Integration (Future)

The prompt builder architecture supports adding LLM API calls:

```python
# prompt_builder.py is ready for extension
# Add your LLM client implementation when needed

# Example future integration:
from your_llm_client import call_llm
prompt = PromptBuilder.build_prompts(market, PromptProvider.GPT)
response = await call_llm(prompt.standard_prompt)
```

## Troubleshooting

### "Invalid Polymarket URL"
- Ensure URL is from `polymarket.com`
- Supported: `/event/...`, `/market/...`, condition IDs

### "Market data expired"
- Market data is cached temporarily
- Send the URL again to refresh

### No arbitrage detected
- Market may be efficiently priced
- Try lowering threshold in Settings

### Bot not responding
- Check `TELEGRAM_BOT_TOKEN` is correct
- Check logs: `LOG_LEVEL=DEBUG python main.py`

## Development

### Running Tests
```bash
pytest
pytest -v  # verbose
```

### Adding a New Prompt Provider

1. Add provider to `PromptProvider` enum in `prompt_builder.py`
2. Implement `build_{provider}_standard()` and `build_{provider}_deep()` methods
3. Update `build_prompts()` to handle new provider
4. Add button in `ui.py`

## License

MIT License

## Disclaimer

This bot is for informational purposes only. Prediction market trading involves risk. Arbitrage detection is based on market data that may change rapidly. Always verify opportunities independently before trading. Not financial advice.
