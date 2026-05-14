import subprocess
import os

print("Running tests...")
with open('log.txt', 'w') as f:
    result = subprocess.run(['python', '-m', 'pytest', 'tests/test_position_sizer.py'], stdout=f, stderr=f, shell=True)
    f.write(f"\nExit code: {result.returncode}")
print("Done.")
