import mmap
try:
    m = mmap.mmap(-1, 16, tagname="jarvis-review2-shm")
    m.write(b"shared"); m.close()
    print("named shared memory ALLOWED")
except PermissionError as e:
    print("named shared memory refused:", e)
