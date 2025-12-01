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

    logging.info(f"Fetched {len(markets['data'])} markets. Starting pre-filtering...")

    # Pass 1: Pre-filter based on summary data
    pre_filtered_summaries = []
    for market_summary in markets["data"]:
        # Filter 1: Active and accepting orders
        if not market_summary.get("active", False) or not market_summary.get("accepting_orders", False):
            continue
        # Filter 2: Category (from summary)
        if any(tag in config["strategy"]["blacklisted_tags"] for tag in market_summary.get("tags", [])):
            continue
        pre_filtered_summaries.append(market_summary)

    logging.info(f"Pre-filtered down to {len(pre_filtered_summaries)} markets. Fetching details...")

    # Pass 2: Fetch details and apply final filters
    for i, market_summary in enumerate(pre_filtered_summaries):
        try:
            logging.debug(f"Fetching details for market {i+1}/{len(pre_filtered_summaries)}: {market_summary.get('question', 'N/A')}")
            time.sleep(0.1) # Rate limiting
            market_detail = client.get_market(market_summary["condition_id"])

            # Filter 3: Liquidity (from detail)
            if float(market_detail.get("volume", 0)) < config["strategy"]["min_volume_usd"]:
                continue

            # Filter 4: Binary Only (from detail)
            if len(market_detail.get("tokens", [])) != 2:
                continue

            # Identify "Yes" and "No" tokens
            yes_token = next((t for t in market_detail["tokens"] if t["outcome"] == "Yes"), None)
            no_token = next((t for t in market_detail["tokens"] if t["outcome"] == "No"), None)
            if yes_token is None: # Fallback for non-standard outcomes
                no_token = market_detail["tokens"][0]
                yes_token = market_detail["tokens"][1]

            yes_price = float(yes_token["price"])

            # Filter 5: Price Range
            if not (0.01 < yes_price < 0.80):
                continue

            # All filters passed
            filtered_markets.append({
                "condition_id": market_summary["condition_id"],
                "question": market_summary["question"],
                "yes_token_id": yes_token["token_id"],
                "no_token_id": no_token["token_id"],
                "baseline_price": yes_price
            })
        except Exception as e:
            logging.debug(f"Could not process market {market_summary.get('condition_id', 'N/A')}: {e}")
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
