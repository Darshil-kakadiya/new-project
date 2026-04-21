import hashlib
from werkzeug.utils import secure_filename

filename = "Boolean_test.txt"
s_filename = secure_filename(filename)
file_id = hashlib.sha256(s_filename.encode()).hexdigest()[:8]

print(f"Original: {filename}")
print(f"Secure: {s_filename}")
print(f"File ID (hash): {file_id}")
print(f"Old logic (slice): {s_filename[:8]}")

if file_id == s_filename[:8]:
    print("MATCH (unlikely)")
else:
    print("MISMATCH (explains 404)")
