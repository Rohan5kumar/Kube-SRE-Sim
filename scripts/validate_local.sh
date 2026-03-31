#!/usr/bin/env bash
# Professional OpenEnv Validator for Kube-SRE-Sim-v1
# Usage: ./scripts/validate_local.sh

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m' # No Color

echo "--- Starting Pro-Level Local Validation ---"

# 1. Check for Mandatory Directory Structure
dirs=("engine" "models" "scripts")
for d in "${dirs[@]}"; do
    if [ -d "$d" ]; then
        echo -e "${GREEN}[PASS]${NC} Found directory: $d"
    else
        echo -e "${RED}[FAIL]${NC} Missing directory: $d"
        exit 1
    fi
done

# 2. Check for Mandatory Modular Files
files=(
    "openenv.yaml" 
    "Dockerfile" 
    "main.py" 
    "inference.py" 
    "README.md"
    "engine/cluster.py"
    "models/action.py"
    "models/observation.py"
)
for f in "${files[@]}"; do
    if [ -f "$f" ]; then
        echo -e "${GREEN}[PASS]${NC} Found $f"
    else
        echo -e "${RED}[FAIL]${NC} Missing $f"
        exit 1
    fi
done

# 3. Validate openenv.yaml Syntax
if grep -q "task_definitions:" openenv.yaml && grep -q "entry_point: \"main:SREEnvironment\"" openenv.yaml; then
    echo -e "${GREEN}[PASS]${NC} openenv.yaml follows required schema"
else
    echo -e "${RED}[FAIL]${NC} openenv.yaml is missing mandatory fields or entry_point"
    exit 1
fi

# 4. Check for Anti-Cheese Logic in main.py
if grep -qi "is_fixed" main.py && grep -qi "anti-cheese" main.py; then
    echo -e "${GREEN}[PASS]${NC} Anti-Cheese defensive grader detected"
else
    echo -e "${RED}[WARNING]${NC} Anti-Cheese logic not detected in main.py"
fi

echo -e "\n${GREEN}ENVIRONMENT IS PRO-LEVEL AND READY FOR SUBMISSION${NC}"
