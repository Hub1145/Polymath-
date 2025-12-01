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

    tracked_market = None
    active_positions = [] # Store condition_ids of traded markets
    open_exit_orders = {}

    # -- Main Loop --
    logging.info("🚀 Starting main monitoring loop...")
    while True:
        try:
            # If we aren't tracking a market, find one
            if not tracked_market:
                tracked_market = scan_and_filter_markets(client, config)
                if not tracked_market:
                    logging.info("No suitable market found. Retrying after interval.")
                    time.sleep(config["strategy"]["poll_interval_seconds"])
                    continue

            # -- Monitor the single tracked market for a spike --
            condition_id = tracked_market["condition_id"]
            if condition_id in active_positions:
                logging.info(f"Already traded {tracked_market['question']}. Finding new market.")
                tracked_market = None
                continue

            try:
                # Get current YES price
                order_book = client.get_order_book(tracked_market["yes_token_id"])
                if not order_book or not order_book.bids or not order_book.asks:
                    logging.warning("Could not get order book for YES token. Skipping cycle.")
                    time.sleep(config["strategy"]["poll_interval_seconds"])
                    continue

                current_yes_price = (float(order_book.bids[0].price) + float(order_book.asks[0].price)) / 2
                baseline_price = tracked_market["baseline_price"]
                diff = current_yes_price - baseline_price

                logging.info(f"Monitoring {tracked_market['question'][:40]}... | Base: {baseline_price:.2f} | Curr: {current_yes_price:.2f} | Diff: {diff:.2f}")

                # -- Trigger Condition --
                if diff >= config["strategy"]["spike_threshold_absolute"]:
                    logging.info(f"📈 Spike Detected in market: {tracked_market['question']}")
                    entry_order = enter_position(client, tracked_market, config)
                    if entry_order and entry_order.order_id:
                        active_positions.append(condition_id)
                        # We will manage the exit in the next loop iteration for simplicity,
                        # but a more robust bot would track the entry order's status here.

            except Exception as e:
                logging.error(f"Error processing market {condition_id}: {e}")

            # -- Manage Exits -- (Simplified for this example)
            # A full implementation would check `client.get_orders()` to see if buys filled, then place sells.
            # This part of the logic remains complex and depends on how you want to manage PnL.
            # For now, we focus on the entry logic.

        except Exception as e:
            logging.critical(f"An unexpected error occurred in the main loop: {e}")

        # Wait for the next poll interval
        poll_interval = config["strategy"]["poll_interval_seconds"]
        logging.info(f"⏳ Waiting for {poll_interval} seconds before next cycle...")
        time.sleep(poll_interval)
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
