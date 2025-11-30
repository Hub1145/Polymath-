import json
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import ApiCreds, OrderArgs, OrderType
from py_order_utils.builders.order_builder import OrderBuilder
from py_order_utils.signer import Signer
import logging
import time

def get_best_bid(client: ClobClient, token_id: str):
    """
    Fetches the order book for a given token and returns the best bid price.

    Args:
        client: An instance of ClobClient.
        token_id: The ID of the token.

    Returns:
        The best bid price as a float, or None if no bids are available.
    """
    try:
        orderbook = client.get_orderbook(token_id)
        # Bids are ordered from highest to lowest, so the first element is the best bid.
        if orderbook.bids:
            return float(orderbook.bids[0].price)
    except Exception as e:
        logging.error(f"Could not fetch order book for token {token_id}: {e}")
    return None

def enter_position(client: ClobClient, market_info: dict, config: dict):
    """
    Executes the entry logic for a trade.

    Args:
        client: An instance of ClobClient authenticated with a private key.
        market_info: A dictionary containing market details.
        config: The configuration dictionary.

    Returns:
        The response from the place_order call, or None if it fails.
    """
    no_token_id = market_info["no_token_id"]
    logging.info(f"🛒 Executing entry for market: {market_info['question']} ({no_token_id})")

    best_bid_price = get_best_bid(client, no_token_id)
    if best_bid_price is None:
        logging.warning(f"No bids found for token {no_token_id}. Cannot enter position.")
        return None

    trade_size = config["strategy"]["trade_size_usdc"]
    # The number of contracts to buy is the total USDC size divided by the price per contract.
    size = str(int(trade_size / best_bid_price))

    order_args = OrderArgs(
        price=str(best_bid_price),
        size=size,
        side="buy",
        token_id=no_token_id,
        order_type=OrderType.LIMIT,
    )

    try:
        signer = Signer(client.get_key())
        order_builder = OrderBuilder(client.get_exchange(), client.get_chain_id(), signer)
        signed_order = order_builder.build_order(order_args)
        resp = client.post_order(signed_order)
        logging.info(f"✅ Successfully placed Limit Buy order for {size} 'No' contracts at {best_bid_price}.")
        return resp
    except Exception as e:
        logging.error(f"❌ Failed to place Limit Buy order: {e}")
        return None

def exit_position(client: ClobClient, filled_order_id: str, entry_price: float, config: dict):
    """
    Executes the exit logic for a trade. Places a Limit Sell to take profit.

    Args:
        client: An instance of ClobClient authenticated with a private key.
        filled_order_id: The ID of the filled entry order.
        entry_price: The price at which the entry order was filled.
        config: The configuration dictionary.

    Returns:
        A dictionary containing the exit order details, or None.
    """
    try:
        # First, get the details of the filled order to determine the token_id and size
        filled_order = client.get_order(filled_order_id)
        if not filled_order:
            logging.error(f"Could not find filled order with ID: {filled_order_id}")
            return None
    except Exception as e:
        logging.error(f"Failed to fetch filled order {filled_order_id}: {e}")
        return None

    token_id = filled_order.token_id
    size = filled_order.size

    profit_target = config["strategy"]["profit_target_percent"]
    exit_price = entry_price * (1 + profit_target)
    # Price must be a multiple of 1e-6
    exit_price = round(exit_price, 6)

    logging.info(f"💰 Placing Limit Sell for token {token_id} at target price {exit_price}.")

    order_args = OrderArgs(
        price=str(exit_price),
        size=size,
        side="sell",
        token_id=token_id,
        order_type=OrderType.LIMIT,
    )

    try:
        signer = Signer(client.get_key())
        order_builder = OrderBuilder(client.get_exchange(), client.get_chain_id(), signer)
        signed_order = order_builder.build_order(order_args)
        resp = client.post_order(signed_order)
        logging.info(f"✅ Successfully placed Limit Sell order for {size} contracts at {exit_price}.")
        # Return info needed for the main loop to track this exit order
        return {
            "order_id": resp.order_id,
            "token_id": token_id,
            "size": size,
            "placed_at": time.time()
        }
    except Exception as e:
        logging.error(f"❌ Failed to place Limit Sell order: {e}")
        return None

def emergency_market_sell(client: ClobClient, token_id: str, size: str):
    """
    Places a market sell order to exit a position quickly.

    Args:
        client: Authenticated ClobClient.
        token_id: The token to sell.
        size: The number of contracts to sell.
    """
    logging.warning(f"🆘 Executing emergency Market Sell for {size} contracts of token {token_id}.")
    order_args = OrderArgs(
        # Price is not needed for market orders, but a placeholder is good practice.
        price="0",
        size=size,
        side="sell",
        token_id=token_id,
        order_type=OrderType.MARKET,
    )
    try:
        signer = Signer(client.get_key())
        order_builder = OrderBuilder(client.get_exchange(), client.get_chain_id(), signer)
        signed_order = order_builder.build_order(order_args)
        resp = client.post_order(signed_order)
        logging.info("✅ Emergency Market Sell order placed successfully.")
        return resp
    except Exception as e:
        logging.error(f"❌ Failed to place emergency Market Sell order: {e}")
        return None
