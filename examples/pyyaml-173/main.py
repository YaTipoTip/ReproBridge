import yaml

def unrelated():
    return 1

print("numeric input")
value = yaml.safe_load("1e+10")
assert isinstance(value, float), "PyYAML #173: scientific notation resolved to string"
