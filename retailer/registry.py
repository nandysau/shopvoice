"""
retailer/registry.py — Maps retailer_id strings → connector classes.
Add one line here to register a new retailer.
"""
from retailer.base import BaseConnector

def get_connector(retailer_id: str) -> BaseConnector:
    """Factory: return a fresh connector instance for the given retailer."""
    if retailer_id == "mock":
        from retailer.mock.connector import MockConnector
        return MockConnector()
    elif retailer_id == "shopify":
        from retailer.shopify.connector import ShopifyConnector
        return ShopifyConnector()
    else:
        raise ValueError(f"Unknown retailer_id: '{retailer_id}'. Add it to retailer/registry.py")
