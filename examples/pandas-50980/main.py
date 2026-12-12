import pandas as pd

def unrelated():
    return "not needed"

print("group check")
frame = pd.DataFrame({"A": [1,1,2,2], "B": [4,5,6,7]})
frame.groupby("A").apply(lambda group: group[group["A"] < "x"])
