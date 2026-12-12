def format_label(cents):
    return f"{cents / 100:.2f}"


def subtotal(lines):
    total = 0
    for item in lines:
        total += item["cents"]
    return total
