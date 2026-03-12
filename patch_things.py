import re
path = '/home/mooseondaloosebot/.openclaw/workspace/fathom_action_items_to_things.py'
text = open(path).read()

old = '''def should_push(owner: str) -> bool:
    owner_l = owner.lower().strip()
    provider_aliases = {"provider", "crm provider", "company", "blue mortgage", "bluemortgage", "massimo"}
    if "client" in owner_l or "prospect" in owner_l:
        return False
    return (
        owner_l.startswith(TARGET_OWNER)
        or owner_l in provider_aliases
        or "provider" in owner_l
        or "company" in owner_l
    )'''

new = '''def should_push(owner: str) -> bool:
    owner_l = owner.lower().strip()
    provider_aliases = {"provider", "crm provider", "company", "blue mortgage", "bluemortgage", "massimo", "mossimo"}
    if "client" in owner_l or "prospect" in owner_l:
        return False
    return (
        owner_l.startswith(TARGET_OWNER)
        or owner_l in provider_aliases
        or "provider" in owner_l
        or "company" in owner_l
        or "mossimo" in owner_l
    )'''

text = text.replace(old, new)
open(path, 'w').write(text)
