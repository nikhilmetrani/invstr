from invstr.data.types import SymbolRef
from invstr.data.yahoo import yahoo_symbol


def test_yahoo_symbol():
    assert yahoo_symbol(SymbolRef("RCI.B", "CAD", "TSE")) == "RCI-B.TO"
    assert yahoo_symbol(SymbolRef("BRK.B", "USD", "NYSE")) == "BRK-B"
    assert yahoo_symbol(SymbolRef("SHOP", "CAD", "TSE")) == "SHOP.TO"
    assert yahoo_symbol(SymbolRef("AAPL", "USD", "NASDAQ")) == "AAPL"
