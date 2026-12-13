"""A tiny shop: the demo's file to edit (made up)."""
from dataclasses import dataclass


@dataclass
class Item:
    name: str
    price: float
    count: int = 1


def total(items: list[Item]) -> float:
    """The price of everything in the basket."""
    return sum(i.price * i.count for i in items)


def receipt(items: list[Item]) -> str:
    lines = [f"{i.name:<12} {i.count} x {i.price:6.2f}" for i in items]
    lines.append(f"{'total':<12} {total(items):12.2f}")
    return "\n".join(lines)


if __name__ == "__main__":
    basket = [Item("tea", 3.5, 2), Item("bread", 2.25), Item("apples", 0.4, 6)]
    print(receipt(basket))
