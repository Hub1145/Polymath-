import json
from py_clob_client.client import ClobClient
from datetime import datetime
import logging
import time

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

    try:
        markets = client.get_markets()
    except Exception as e:
        logging.error(f"Failed to fetch markets: {e}")
        return []

    logging.info(f"Fetched {len(markets['data'])} markets. Applying all filters...")

    for i, market_summary in enumerate(markets["data"]):
        try:
            logging.debug(f"Processing market {i+1}/{len(markets['data'])}: {market_summary.get('question', 'N/A')}")

            # Filter 1: Active and accepting orders (from summary)
            if not market_summary.get("active", False) or not market_summary.get("accepting_orders", False):
                logging.debug(" -> Skipping: Market is not active or not accepting orders.")
                continue

            # Filter 2: Category (from summary)
            if any(tag in config["strategy"]["blacklisted_tags"] for tag in market_summary.get("tags", [])):
                logging.debug(f" -> Skipping: Blacklisted tag found in {market_summary.get('tags', [])}.")
                continue

            # Fetch detailed market data
            time.sleep(0.1) # Rate limiting
            market_detail = client.get_market(market_summary.get("condition_id"))

            # Filter 3: Liquidity (from detail)
            volume = float(market_detail.get("volume", 0))
            if volume < config["strategy"]["min_volume_usd"]:
                logging.debug(f" -> Skipping: Volume ${volume:,.2f} is below threshold.")
                continue

            # Filter 4: Binary Only (from detail)
            tokens = market_detail.get("tokens", [])
            if len(tokens) != 2:
                logging.debug(f" -> Skipping: Market is not binary (found {len(tokens)} outcomes).")
                continue

            # Identify "Yes" and "No" tokens
            yes_token = next((t for t in tokens if t["outcome"] == "Yes"), None)
            no_token = next((t for t in tokens if t["outcome"] == "No"), None)
            if yes_token is None: # Fallback for non-standard outcomes (e.g., team names)
                logging.debug(" -> Using fallback to identify Yes/No tokens.")
                no_token = tokens[0]
                yes_token = tokens[1]

            yes_price = float(yes_token["price"])

            # Filter 5: Price Range
            if not (0.01 < yes_price < 0.80):
                logging.debug(f" -> Skipping: Price {yes_price:.2f} is outside of range.")
                continue

            # All filters passed
            logging.info(f" -> ✅ Market PASSED all filters: {market_summary.get('question', 'N/A')}")
            filtered_markets.append({
                "condition_id": market_summary.get("condition_id"),
                "question": market_summary.get("question"),
                "yes_token_id": yes_token["token_id"],
                "no_token_id": no_token["token_id"],
                "baseline_price": yes_price
            })
        except Exception as e:
            logging.debug(f" -> ❌ Error processing market {market_summary.get('condition_id', 'N/A')}: {e}")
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
