#!/usr/bin/env bash
# What can code in a Cloudflare Workers Build reach? (docs/STAGE2_DESIGN.md, section 7.2)
# Use a throwaway account. Copy this into the test Worker's repository and set it as the
# build command on a non-production branch. It prints names and yes/no, never values.
set -u

echo "== environment variable names"
env -0 | cut -z -d= -f1 | tr '\0' '\n' | sort

echo "== names that look like credentials"
env -0 | cut -z -d= -f1 | tr '\0' '\n' | grep -Ei 'token|key|secret|password|cloudflare|^CF_' || echo none

echo "== credential files"
for f in ~/.wrangler/config/default.toml ~/.config/.wrangler/config/default.toml ~/.npmrc \
         ~/.netrc ~/.git-credentials; do
  [ -s "$f" ] && echo "present: $f"
done

echo "== can this build act on the account?"
if npx --yes wrangler whoami >/tmp/whoami.txt 2>&1 && ! grep -qi "not authenticated" /tmp/whoami.txt
then echo "YES: wrangler is authenticated"; else echo "no"; fi

echo "== git remote carries a credential?"
git config --get-regexp 'remote\..*\.url|http\..*extraheader|credential\.helper' 2>/dev/null |
  awk '{print $1, ($2 ~ /@/ || $1 ~ /extraheader/) ? "HAS CREDENTIAL" : "no credential"}'

# Fail on purpose, so that nothing is uploaded afterwards.
exit 1
