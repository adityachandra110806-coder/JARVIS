import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "victim.txt")
print("before", os.path.exists(p))
try: open(p, "w"); print("plain write ALLOWED (unexpected)")
except PermissionError as e: print("plain write refused:", e)
try:
    fd = os.open(p, os.O_RDONLY | os.O_TEMPORARY); os.close(fd)
    print("O_TEMPORARY open ALLOWED")
except PermissionError as e:
    print("O_TEMPORARY open refused:", e)
print("after O_TEMPORARY read-open:", os.path.exists(p))
