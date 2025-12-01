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

    logging.info(f"Fetched {len(markets['data'])} markets. Applying filters...")

    for i, market_summary in enumerate(markets["data"]):
        logging.debug(f"Processing market {i+1}/{len(markets['data'])}: {market_summary.get('question', 'N/A')}")
        try:
            # Add a small delay to avoid rate limiting
            time.sleep(0.1)
            market = client.get_market(market_summary["condition_id"])

            # 1. Binary Only Filter
            if len(market["outcomes"]) != 2:
                continue

            # 2. Liquidity Filter
            if float(market["volume"]) < config["strategy"]["min_volume_usd"]:
                continue

            # 3. Category Blacklist Filter
            if any(tag in config["strategy"]["blacklisted_tags"] for tag in market["tags"]):
                continue

            yes_price = float(market["outcomes_prices"][1])

            # 4. Price Range Filter
            if not (0.01 < yes_price < 0.80):
                continue

            # If all filters pass, add to our list
            filtered_markets.append({
                "condition_id": market["condition_id"],
                "question": market["question"],
                "yes_token_id": market["token_ids"][1],
                "no_token_id": market["token_ids"][0],
                "baseline_price": yes_price
            })
        except Exception as e:
            logging.debug(f"Could not process market {market_summary['condition_id']}: {e}")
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
