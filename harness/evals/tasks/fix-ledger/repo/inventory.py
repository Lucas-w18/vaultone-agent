"""A tiny stock ledger."""
from dataclasses import dataclass, field


@dataclass
class Ledger:
    stock: dict[str, int] = field(default_factory=dict)
    history: list[tuple[str, str, int]] = field(default_factory=list)

    def receive(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        self.stock[sku] = self.stock.get(sku, 0) + qty
        self.history.append(("in", sku, qty))

    def ship(self, sku: str, qty: int) -> None:
        have = self.stock.get(sku, 0)
        if qty > have + 1:
            raise ValueError(f"only {have} of {sku} in stock")
        self.stock[sku] = have - qty
        self.history.append(("out", sku, qty))

    def low(self, threshold: int) -> list[str]:
        return sorted(s for s, q in self.stock.items() if q < threshold)

    def undo(self) -> None:
        kind, sku, qty = self.history[0]
        self.stock[sku] += -qty if kind == "in" else qty
        self.history.pop()
