import numpy as np

for power in (32, 48, 52, 53):
    stride = -(2**power + 1)
    print(power, np.arange(0, stride - 1, stride, dtype=np.int64))
