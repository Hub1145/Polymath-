import json
from py_clob_client.client import ClobClient
from datetime import datetime
import logging
import time
import requests

def fetch_gamma_markets():
    """
    Fetches all active markets from the Gamma API.
    """
    try:
        url = "https://gamma-api.polymarket.com/markets"
        response = requests.get(url, params={"closed": "false", "limit": 1000})
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logging.error(f"Failed to fetch markets from Gamma API: {e}")
        return []

def scan_and_filter_markets(client: ClobClient, config: dict):
    """
    Scans and filters markets based on the strategy criteria in the config file.

    Args:
        client: An instance of ClobClient.
        config: The configuration dictionary.

    Returns:
        A list of dictionaries, where each dictionary represents a filtered market
        with its baseline price.
    """
    logging.info("🔎 Starting market scan...")
    filtered_markets = []

    markets = fetch_gamma_markets()
    if not markets:
        return []

    logging.info(f"Fetched {len(markets)} markets from Gamma API. Applying filters...")

    for i, market in enumerate(markets):
        try:
            logging.debug(f"Processing market {i+1}/{len(markets)}: {market.get('question', 'N/A')}")

            # Filter 1: Category
            if any(tag in config["strategy"]["blacklisted_tags"] for tag in market.get("tags", [])):
                logging.debug(f" -> Skipping: Blacklisted tag found in {market.get('tags', [])}.")
                continue

            # Filter 2: Liquidity
            volume = float(market.get("volume", 0))
            if volume < config["strategy"]["min_volume_usd"]:
                logging.debug(f" -> Skipping: Volume ${volume:,.2f} is below threshold.")
                continue

            # Filter 3: Binary Only
            outcomes = market.get("outcomes", [])
            outcome_prices = market.get("outcomePrices", [])
            if len(outcomes) != 2 or len(outcome_prices) != 2:
                logging.debug(f" -> Skipping: Market is not binary (found {len(outcomes)} outcomes).")
                continue

            # Filter 4: Price Range
            yes_price = float(outcome_prices[1]) # Assuming "Yes" is the second outcome
            if not (0.01 < yes_price < 0.80):
                logging.debug(f" -> Skipping: Price {yes_price:.2f} is outside of range.")
                continue

            # All filters passed
            logging.info(f" -> ✅ Market PASSED all filters: {market.get('question', 'N/A')}")
            filtered_markets.append({
                "condition_id": market["conditionId"],
                "question": market["question"],
                "yes_token_id": market["clobTokenIds"][1],
                "no_token_id": market["clobTokenIds"][0],
                "baseline_price": yes_price
            })
        except Exception as e:
            logging.debug(f" -> ❌ Error processing market {market.get('question', 'N/A')}: {e}")
            continue

    logging.info(f"✅ Found {len(filtered_markets)} markets matching the criteria.")
    return filtered_markets

if __name__ == '__main__':
    # Example usage for testing
    with open('config.json', 'r') as f:
        config = json.load(f)

    # This is a read-only client for scanning, no private key needed for this part
    scanner_client = ClobClient(config["api"]["host"], chain_id=config["api"]["chain_id"])

    eligible_markets = scan_and_filter_markets(scanner_client, config)
    print("Eligible Markets:")
    for m in eligible_markets:
        print(json.dumps(m, indent=2))
