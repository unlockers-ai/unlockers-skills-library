#!/usr/bin/env bash
# read-key.sh <file> <variable>: print that one variable's value from a .env file,
# or the whole file when it is nothing but a key. The file may hold other secrets:
# it is never sourced, and nothing else of it is ever returned.
set -euo pipefail
file="$1" name="$2"
fail() { echo "read-key: $*" >&2; exit 1; }
[ -r "$file" ] || fail "cannot read $file"
[[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || fail "not a variable name: $name"
line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?$name=" "$file" | tail -1 || true)"
if [ -n "$line" ]; then
  value="${line#*=}"
elif [ "$(grep -c . "$file")" -eq 1 ] && ! grep -q '=' "$file"; then
  value="$(cat "$file")"
else
  fail "$file has no $name"
fi
value="${value%$'\r'}"
case "$value" in
  \"*) value="${value#\"}"; value="${value%%\"*}" ;;
  \'*) value="${value#\'}"; value="${value%%\'*}" ;;
  *) value="${value%%[[:space:]]*}" ;;
esac
[ -n "$value" ] || fail "$name is empty in $file"
printf '%s' "$value"
