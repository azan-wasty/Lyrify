with open('README.md', 'r', encoding='utf-8', errors='replace') as f:
    content = f.read()

import re
for m in re.finditer(r'on a Mac', content):
    start = max(0, m.start()-30)
    end = min(len(content), m.end()+30)
    print(f"Found at position {m.start()}: ...{content[start:end]}...")
    print("---")
