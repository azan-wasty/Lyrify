with open('README.md', 'r', encoding='utf-8', errors='replace') as f:
    content = f.read()

# Check for remaining macOS references
import re
has_macos = 'macOS' in content
has_download_mac = 'Download for macOS' in content
has_on_mac = 'on a Mac' in content

print(f"macOS string: {'FOUND' if has_macos else 'REMOVED'}")
print(f"Download for macOS badge: {'FOUND' if has_download_mac else 'REMOVED'}")
print(f"on a Mac: {'FOUND' if has_on_mac else 'REMOVED'}")

# Print first 30 lines
lines = content.split('\n')[:30]
for i, line in enumerate(lines, 1):
    print(f"{i}: {line[:80]}")
