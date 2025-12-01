import json
import time
import logging
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds
from market_scanner import scan_and_filter_markets
from execution import enter_position, exit_position, emergency_market_sell

class EmojiFormatter(logging.Formatter):
    """
    A custom logging formatter that adds emojis based on the log level.
    """
    LOG_LEVEL_EMOJIS = {
        logging.DEBUG: "🐛",
        logging.INFO: "ℹ️",
        logging.WARNING: "⚠️",
        logging.ERROR: "❌",
        logging.CRITICAL: "🔥",
    }

    def format(self, record):
        emoji = self.LOG_LEVEL_EMOJIS.get(record.levelno, "")
        record.msg = f"{emoji} {record.msg}" if emoji else record.msg
        return super().format(record)

def setup_logging(config: dict):
    """
    Sets up logging for the bot.
    """
    log_level = config["logging"].get("level", "INFO").upper()

    # Get the root logger
    logger = logging.getLogger()
    logger.setLevel(log_level)

    # Create a handler
    handler = logging.StreamHandler()

    # Create a formatter and add it to the handler
    formatter = EmojiFormatter('%(asctime)s - %(levelname)s - %(message)s')

    handler.setFormatter(formatter)

    # Add the handler to the logger
    if not logger.handlers:
        logger.addHandler(handler)

def main():
    """
    The main entry point for the trading bot.
    """
    with open('config.json', 'r') as f:
        config = json.load(f)

    setup_logging(config)

    try:
        client = ClobClient(
            host=config["api"]["host"],
            chain_id=config["api"]["chain_id"],
        )
        client.set_api_creds({
            "apiKey": config["api"]["api_key"],
            "apiSecret": config["api"]["api_secret"],
            "passphrase": config["api"]["api_passphrase"],
        })
        logging.info("Successfully initialized ClobClient with API keys.")
    except Exception as e:
        logging.error(f"Failed to initialize ClobClient: {e}")
        return

    # -- Phase 1: Initial Market Scan --
    eligible_markets = scan_and_filter_markets(client, config)
    if not eligible_markets:
        logging.warning("No eligible markets found on startup. Exiting.")
        return

    active_positions = {}  # K: condition_id, V: entry_order_id
    open_exit_orders = {}  # K: exit_order_id, V: {details}

    # -- Main Loop --
    logging.info("🚀 Starting main monitoring loop...")
    while True:
        try:
            # -- Phase 1: Scan for new markets --
            eligible_markets = scan_and_filter_markets(client, config)
            if not eligible_markets:
                logging.warning("No eligible markets found in this cycle.")
            else:
                # -- Phase 2: Monitor Prices for Triggers --
                logging.info("📡 Checking prices for triggers...")
                for market in eligible_markets:
                    condition_id = market["condition_id"]

                    # Avoid re-entering a position we're already in
                    if condition_id in active_positions:
                        continue

                    try:
                        current_market_state = client.get_market(condition_id)
                        current_yes_price = float(current_market_state["outcomes_prices"][1])

                        baseline_price = market["baseline_price"]
                        spike_threshold = config["strategy"]["spike_threshold_absolute"]

                        # -- Trigger Condition --
                        if current_yes_price - baseline_price >= spike_threshold:
                            logging.info(f"📈 Spike Detected in market: {market['question']}")
                            logging.info(f"Baseline: {baseline_price}, Current: {current_yes_price}, Threshold: {spike_threshold}")

                            # -- Phase 3: Execute Entry --
                            entry_order = enter_position(client, market, config)
                            if entry_order and entry_order.order_id:
                                active_positions[condition_id] = {
                                    "order_id": entry_order.order_id,
                                    "entry_price": float(entry_order.price),
                                    "timestamp": time.time()
                                }
                                logging.info(f"✅ Position opened for {condition_id}. Tracking order {entry_order.order_id}.")
                    except Exception as e:
                        logging.error(f"Error processing market {condition_id}: {e}")

            # -- Phase 4: Manage Exits for Filled Positions --
            if active_positions:
                filled_positions_to_exit = []
                for cid, pos in list(active_positions.items()):
                    try:
                        order_status = client.get_order(pos["order_id"])
                        if order_status.is_filled:
                            logging.info(f"🎉 Entry order {pos['order_id']} for {cid} is FILLED!")
                            exit_order_details = exit_position(client, pos["order_id"], pos["entry_price"], config)
                            if exit_order_details:
                                open_exit_orders[exit_order_details["order_id"]] = exit_order_details
                            # Mark for removal from active_positions
                            filled_positions_to_exit.append(cid)
                    except Exception as e:
                        logging.error(f"Could not check status of entry order {pos['order_id']}: {e}")

                # Clean up active_positions
                for cid in filled_positions_to_exit:
                    del active_positions[cid]

            # -- Fallback: Check for stuck Limit Sells --
            if open_exit_orders:
                stale_exits_to_cancel = []
                for oid, exit_details in list(open_exit_orders.items()):
                    time_since_placed = time.time() - exit_details["placed_at"]
                    # 5 minutes = 300 seconds
                    if time_since_placed > 300:
                        logging.warning(f"Exit order {oid} has been open for > 5 minutes. Cancelling and market selling.")
                        try:
                            # Cancel the stale limit sell
                            client.cancel(oid)
                            # Place a market sell
                            emergency_market_sell(client, exit_details["token_id"], exit_details["size"])
                            stale_exits_to_cancel.append(oid)
                        except Exception as e:
                            logging.error(f"Failed to cancel/market-sell for stale order {oid}: {e}")

                # Clean up open_exit_orders
                for oid in stale_exits_to_cancel:
                    del open_exit_orders[oid]

        except Exception as e:
            logging.critical(f"An unexpected error occurred in the main loop: {e}")

        # Wait for the next poll interval
        poll_interval = config["strategy"]["poll_interval_seconds"]
        logging.info(f"⏳ Waiting for {poll_interval} seconds before next cycle...")
        time.sleep(poll_interval)


if __name__ == '__main__':
    main()
