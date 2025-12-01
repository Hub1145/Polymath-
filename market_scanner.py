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
        try:
            # Safely access keys that might be missing
            volume = market_summary.get("volume")
            tags = market_summary.get("tags", [])
            condition_id = market_summary.get("condition_id")
            question = market_summary.get("question")

            if not all([volume, condition_id, question]):
                logging.debug(f"Skipping malformed market summary: {market_summary}")
                continue

            # Filter 1: Liquidity (from summary)
            if float(volume) < config["strategy"]["min_volume_usd"]:
                continue

            # Filter 2: Category (from summary)
            if any(tag in config["strategy"]["blacklisted_tags"] for tag in tags):
                continue

            # Fetch detailed market data for price and outcome check
            time.sleep(0.1) # Rate limiting
            market_detail = client.get_market(condition_id)

            # Filter 3: Binary Only (from detail)
            if len(market_detail.get("tokens", [])) != 2:
                continue

            # Identify "Yes" and "No" tokens. Assume "No" is first if not explicit.
            yes_token = next((t for t in market_detail["tokens"] if t["outcome"] == "Yes"), None)
            no_token = next((t for t in market_detail["tokens"] if t["outcome"] == "No"), None)

            # Fallback if "Yes"/"No" isn't used (e.g. team names)
            if yes_token is None:
                no_token = market_detail["tokens"][0]
                yes_token = market_detail["tokens"][1]

            yes_price = float(yes_token["price"])

            # Filter 4: Price Range (from detail)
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
