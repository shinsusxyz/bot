# Polymarket Telegram Bot

A Telegram bot that analyzes Polymarket prediction markets using LLM-powered analysis and monitors for arbitrage opportunities.

## Features

### Market Analysis
- **URL Support**: Handles various Polymarket URL formats (events, markets, with tracking params)
- **Data Extraction**: Fetches market title, description, rules, outcomes, probabilities, volume, liquidity
- **Prompt Generation**: Creates structured prompts for LLM analysis (Standard and Deep Research modes)
- **LLM Integration**: Supports OpenAI and Anthropic providers for automated analysis
- **Output Format**: Returns market summary, TL;DR (5-8 bullets), and full analysis

### Arbitrage Monitoring
- **Watchlist**: Monitor multiple markets for arbitrage opportunities
- **Spread Detection**: Detects complete-set arbitrage when `sum(asks) < 1.0 - threshold`
- **Order Book Analysis**: Uses best ask prices or VWAP for target position sizes
- **Anti-Spam Controls**: Configurable cooldowns, thresholds, and quiet hours
- **Persistent Storage**: SQLite database survives restarts

## Quick Start

### Prerequisites
- Python 3.11+
- Telegram Bot Token (from [@BotFather](https://t.me/botfather))
- LLM API Key (OpenAI or Anthropic)

### Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/your-repo/polymarket-telegram-bot.git
   cd polymarket-telegram-bot
   ```

2. **Create virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # Linux/Mac
   # or: venv\Scripts\activate  # Windows
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment**
   ```bash
   cp .env.example .env
   # Edit .env with your credentials
   ```

5. **Run the bot**
   ```bash
   python -m src.main
   ```

### Docker Deployment

```bash
# Build and run
docker-compose up -d

# View logs
docker-compose logs -f

# Stop
docker-compose down
```

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `TELEGRAM_BOT_TOKEN` | Telegram bot token (required) | - |
| `LLM_PROVIDER` | `openai` or `anthropic` | `openai` |
| `OPENAI_API_KEY` | OpenAI API key | - |
| `OPENAI_MODEL` | OpenAI model name | `gpt-4-turbo-preview` |
| `ANTHROPIC_API_KEY` | Anthropic API key | - |
| `ANTHROPIC_MODEL` | Anthropic model name | `claude-3-opus-20240229` |
| `DATABASE_PATH` | SQLite database path | `data/bot.db` |
| `DEFAULT_POLL_INTERVAL_SECONDS` | Monitoring interval | `60` |
| `DEFAULT_SPREAD_THRESHOLD` | Alert threshold | `0.03` (3%) |
| `DEFAULT_TARGET_USD` | VWAP calculation size | `100` |
| `DEFAULT_COOLDOWN_MINUTES` | Alert cooldown | `30` |
| `LOG_LEVEL` | Logging level | `INFO` |

## Bot Commands

| Command | Description |
|---------|-------------|
| `/start` | Start the bot and show welcome message |
| `/help` | Show detailed help |
| `/analyze <url>` | Analyze a Polymarket market |
| `/watch <url>` | Start monitoring a market |
| `/unwatch <market_id>` | Stop monitoring a market |
| `/watchlist` | View your watched markets |
| `/settings` | Configure alert settings |
| `/status` | Show bot status |

## Usage Examples

### Analyzing a Market

```
/analyze https://polymarket.com/event/presidential-election-2024
```

The bot will:
1. Fetch market data (outcomes, prices, volume, rules)
2. Display a summary with current probabilities
3. Offer options: Quick Analysis, Deep Research, or Prompts Only
4. Return both TL;DR and Full Analysis

### Monitoring for Arbitrage

```
/watch https://polymarket.com/event/presidential-election-2024
```

The bot will:
1. Add the market to your watchlist
2. Periodically check for arbitrage opportunities
3. Alert you when `sum(best_asks) < 1.0 - threshold`

### Configuring Alerts

Use `/settings` to configure:
- **Spread Threshold**: Minimum spread to trigger alerts (1-10%)
- **Target USD**: Position size for VWAP calculation ($50-$5000)
- **Cooldown**: Minimum time between alerts (15 min - 12 hours)
- **Quiet Hours**: Suppress alerts during specified hours

## Architecture

```
src/
├── main.py                 # Entry point
├── config.py               # Configuration management
├── bot/
│   ├── handlers.py         # Telegram command handlers
│   └── keyboards.py        # Inline keyboards
├── polymarket/
│   ├── client.py           # Polymarket API client
│   ├── parser.py           # URL parsing
│   └── models.py           # Data models
├── prompts/
│   └── builder.py          # LLM prompt generation
├── llm/
│   ├── client.py           # LLM interface
│   └── providers/          # OpenAI, Anthropic implementations
├── monitoring/
│   ├── scheduler.py        # Async monitoring loop
│   ├── arbitrage.py        # Spread detection logic
│   └── alerts.py           # Alert management
└── database/
    └── models.py           # SQLite persistence
```

## Arbitrage Detection Logic

### Binary Markets (YES/NO)
```
spread = 1.0 - (YES_ask + NO_ask)
if spread > threshold:
    alert("Arbitrage opportunity: {spread}%")
```

### Multi-Outcome Markets
```
spread = 1.0 - sum(outcome_i_ask for all outcomes)
if spread > threshold:
    alert("Complete-set arbitrage: {spread}%")
```

### Anti-Spam Rules
1. Spread must exceed user's threshold
2. Either: no previous alert, OR improvement >= delta_improvement, OR cooldown passed
3. Not during quiet hours

## API Integration

### Polymarket APIs Used
- **Gamma API** (`gamma-api.polymarket.com`): Market metadata, prices
- **CLOB API** (`clob.polymarket.com`): Order book data

### LLM Providers
- **OpenAI**: GPT-4 Turbo recommended
- **Anthropic**: Claude 3 Opus recommended

## Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src

# Run specific tests
pytest tests/test_parser.py -v
```

## Development

### Code Style
```bash
# Format code
black src/ tests/

# Lint
ruff check src/ tests/

# Type check
mypy src/
```

### Adding a New LLM Provider

1. Create `src/llm/providers/your_provider.py`
2. Implement `BaseLLMProvider` interface
3. Add to `src/llm/client.py` factory method
4. Add config options to `src/config.py`

## Troubleshooting

### Common Issues

**"Invalid Polymarket URL"**
- Ensure the URL is from polymarket.com
- Supported formats: `/event/...`, `/market/...`, condition IDs

**"LLM API Error"**
- Check API key is valid
- Verify model name is correct
- Check rate limits

**"No arbitrage opportunity"**
- Market may be efficiently priced
- Try lowering threshold in settings

### Logs

```bash
# Docker logs
docker-compose logs -f polymarket-bot

# Local logs
LOG_LEVEL=DEBUG python -m src.main
```

## License

MIT License - see LICENSE file for details.

## Disclaimer

This bot is for informational purposes only. Prediction market trading involves risk. The arbitrage detection is based on market data that may change rapidly. Always verify opportunities independently before trading. Not financial advice.
