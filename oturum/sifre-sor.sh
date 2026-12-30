#!/usr/bin/env bash
# sudo -A: şifreyi 3.1 penceresi sorar
exec /usr/bin/python3 "$(dirname "$(readlink -f "$0")")/onay.py" sor "$@"
