import numpy as np

def show_limits():
    print(np.iinfo(np.int64))

show_limits()
step = -(2**53 + 1)
stop = step - 1
expected = list(range(0, stop, step))
actual = np.arange(0, stop, step, dtype=np.int64).tolist()
print("requested", expected, "observed", actual)
assert actual == expected, f"arange returned {actual} instead of {expected}"
