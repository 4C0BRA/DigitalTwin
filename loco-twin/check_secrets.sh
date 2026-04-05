#!/usr/bin/env bash
# ============================================================
#  check_secrets.sh — Pre-commit Secret Scanner
#  Supplement A §7.2: "NEVER commit .env to Git"
#
#  Scans repository source code for hardcoded credentials.
#  Ignores: .env files, node_modules/, dist/, __pycache__,
#           .git/, *.lock, *.png, *.pdf, *.webp
#
#  Usage:
#    chmod +x check_secrets.sh && ./check_secrets.sh
#
#  Exit codes:
#    0 — clean (no secrets found)
#    1 — secrets or high-risk patterns detected
# ============================================================

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PASS=0
FAIL=0
TOTAL=0
RESULTS=()

# ── Color output ─────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

# ── Exclusion flags for grep ─────────────────────────────────
EXCLUDE_DIRS='--exclude-dir=node_modules --exclude-dir=.git --exclude-dir=dist --exclude-dir=__pycache__ --exclude-dir=.venv --exclude-dir=venv --exclude-dir=build --exclude-dir=.next'
EXCLUDE_FILES='--exclude=*.lock --exclude=*.png --exclude=*.jpg --exclude=*.pdf --exclude=*.webp --exclude=*.ico --exclude=check_secrets.sh --exclude=*.env.example'

echo ""
echo -e "${BOLD}${CYAN}════════════════════════════════════════════════════${RESET}"
echo -e "${BOLD}${CYAN}  loco-twin Secret Scanner — Pre-commit Check${RESET}"
echo -e "${BOLD}${CYAN}════════════════════════════════════════════════════${RESET}"
echo -e "  Repo: ${REPO_ROOT}"
echo ""

# ── Helper: run one check ─────────────────────────────────────
check() {
    local name="$1"
    local pattern="$2"
    local severity="${3:-HIGH}"
    local description="$4"

    TOTAL=$((TOTAL + 1))

    # Run grep (exit 1 = no matches = good)
    local hits
    hits=$(grep -rn --include="*.py" --include="*.js" --include="*.jsx" --include="*.ts" \
           --include="*.tsx" --include="*.yaml" --include="*.yml" --include="*.toml" \
           --include="*.cfg" --include="*.conf" --include="*.sh" --include="*.json" \
           $EXCLUDE_DIRS $EXCLUDE_FILES \
           -E "$pattern" "$REPO_ROOT" 2>/dev/null \
           | grep -v "\.env" \
           | grep -v "example\|placeholder\|CHANGE_ME\|change_me\|your_secret\|<your\|TODO\|FIXME" \
           | grep -v "^Binary" \
           || true)

    if [ -z "$hits" ]; then
        echo -e "  ${GREEN}✅ PASS${RESET}  ${name}"
        PASS=$((PASS + 1))
    else
        local count
        count=$(echo "$hits" | wc -l | tr -d ' ')
        echo -e "  ${RED}❌ ${severity}${RESET}  ${name} (${count} match(es))"
        echo -e "       ${YELLOW}↳ ${description}${RESET}"
        while IFS= read -r line; do
            echo -e "         ${RED}${line}${RESET}"
        done <<< "$hits"
        RESULTS+=("$name: $count match(es)")
        FAIL=$((FAIL + 1))
    fi
}

# ── Pattern checks ────────────────────────────────────────────

echo -e "${BOLD}[1/6] JWT & Auth Secrets${RESET}"
check "Hardcoded JWT_SECRET assignment" \
    'JWT_SECRET\s*=\s*["\x27][^"\x27$\{][^"\x27]{8,}["\x27]' \
    "HIGH" "JWT secret must come from env var, not source code"

check "Hardcoded Bearer token" \
    'Bearer\s+[A-Za-z0-9\-_\.]{20,}' \
    "HIGH" "Bearer tokens must not be committed"

check "HS256/HS512 key literal" \
    'secret\s*=\s*["\x27][a-zA-Z0-9!@#\$%\^&\*]{16,}["\x27]' \
    "HIGH" "Crypto key must come from environment"

echo ""
echo -e "${BOLD}[2/6] Database Credentials${RESET}"
check "Hardcoded DB password in URL" \
    'postgresql://[^:@]+:[^@\$\{]{3,}@' \
    "HIGH" "Database URL with literal password found"

check "Hardcoded POSTGRES_PASSWORD" \
    'POSTGRES_PASSWORD\s*=\s*["\x27][^"\x27\$\{]{3,}["\x27]' \
    "MEDIUM" "DB password should come from \${DB_PASSWORD}"

check "Generic password literals" \
    'password\s*=\s*["\x27][^"\x27\$\{]{4,}["\x27]' \
    "MEDIUM" "Literal password strings in source"

echo ""
echo -e "${BOLD}[3/6] API Keys & Tokens${RESET}"
check "Generic API key pattern" \
    'api[_-]?key\s*=\s*["\x27][A-Za-z0-9+/=\-_]{20,}["\x27]' \
    "HIGH" "API key must not be in source"

check "Private key header" \
    '-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----' \
    "CRITICAL" "Private key material in source code!"

echo ""
echo -e "${BOLD}[4/6] Admin Credentials${RESET}"
check "Hardcoded ADMIN_PASSWORD" \
    'ADMIN_PASSWORD\s*=\s*["\x27][^"\x27\$\{]{3,}["\x27]' \
    "MEDIUM" "Admin password should come from env, not be hardcoded"

echo ""
echo -e "${BOLD}[5/6] .env File Committed${RESET}"
if git -C "$REPO_ROOT" ls-files --error-unmatch ".env" &>/dev/null 2>&1; then
    echo -e "  ${RED}❌ CRITICAL${RESET}  .env file is tracked by Git!"
    RESULTS+=(".env is committed to Git")
    FAIL=$((FAIL + 1))
    TOTAL=$((TOTAL + 1))
else
    echo -e "  ${GREEN}✅ PASS${RESET}  .env not committed to Git"
    PASS=$((PASS + 1))
    TOTAL=$((TOTAL + 1))
fi

# Check .gitignore covers .env
echo ""
echo -e "${BOLD}[6/6] .gitignore Safety${RESET}"
if grep -q "^\.env$\|^\.env\b" "${REPO_ROOT}/.gitignore" 2>/dev/null; then
    echo -e "  ${GREEN}✅ PASS${RESET}  .gitignore covers .env"
    PASS=$((PASS + 1))
else
    echo -e "  ${YELLOW}⚠ WARN${RESET}   .env not in .gitignore — add: echo '.env' >> .gitignore"
    RESULTS+=(".env not in .gitignore")
    FAIL=$((FAIL + 1))
fi
TOTAL=$((TOTAL + 1))

# ── Summary ───────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${CYAN}════════════════════════════════════════════════════${RESET}"
echo -e "${BOLD}  SUMMARY: ${PASS}/${TOTAL} passed${RESET}"
echo -e "${BOLD}${CYAN}════════════════════════════════════════════════════${RESET}"

if [ ${#RESULTS[@]} -gt 0 ]; then
    echo -e ""
    echo -e "${RED}${BOLD}  Issues found:${RESET}"
    for r in "${RESULTS[@]}"; do
        echo -e "  ${RED}• ${r}${RESET}"
    done
    echo ""
    echo -e "${RED}  ❌ BLOCK: Fix all issues before git push.${RESET}"
    exit 1
else
    echo ""
    echo -e "${GREEN}${BOLD}  ✅ CLEAN — Safe to push.${RESET}"
    echo ""
    exit 0
fi
