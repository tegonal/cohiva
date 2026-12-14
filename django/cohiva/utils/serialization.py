def dict_keys_to_int(old: dict):
    new = {}
    for key, value in old.items():
        try:
            new[int(key)] = value
        except ValueError:
            new[key] = value
    return new
