#!/bin/bash
# One-shot candidate TSA diagnostic. Never writes research state.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
cd "$d"
export LC_ALL=C TZ=UTC
fetch() { curl --fail --silent --show-error --proto '=https' --max-time 20 --max-filesize 4194304 "$1" -o "$2"; }
fetch https://freetsa.org/files/cacert.pem root.pem
fetch https://freetsa.org/files/tsa.crt signer.pem
fetch https://www.freetsa.org/crl/root_ca.crl crl.raw
check_cert() {
  local file="$1" expected="$2" raw der
  raw=$(sha256sum "$file" | cut -d' ' -f1)
  der=$(openssl x509 -in "$file" -outform DER | sha256sum | cut -d' ' -f1)
  if [[ "$raw" != "$expected" && "$der" != "$expected" ]]; then
    echo "STOP: published certificate hash mismatch ($file)" >&2; return 1
  fi
}
check_cert root.pem 2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438
check_cert signer.pem 8bfb0305bb64e2571ca507552ef3245cb1c2fee8728e0ff8689225081ea13467
echo 'Published certificate hashes: OK'
if ! openssl crl -in crl.raw -out crl.pem 2>/dev/null; then
  openssl crl -inform DER -in crl.raw -out crl.pem
fi
openssl crl -in crl.pem -CAfile root.pem -verify -noout
openssl crl -in crl.pem -noout -lastupdate -nextupdate
openssl verify -auth_level 2 -purpose timestampsign -CAfile root.pem -CRLfile crl.pem -crl_check_all signer.pem
printf 'Football First synthetic TSA connectivity diagnostic only\n' > sample.txt
openssl ts -query -data sample.txt -sha256 -cert -out sample.tsq
code=$(curl --fail --silent --show-error --proto '=https' --max-time 20 --max-filesize 4194304 -H 'Content-Type: application/timestamp-query' --data-binary @sample.tsq -D headers -o sample.tsr -w '%{http_code}' https://freetsa.org/tsr)
[[ "$code" == 200 ]]
grep -qiE '^Content-Type:[[:space:]]*application/timestamp-reply([;[:space:]]|$)' headers
openssl ts -verify -in sample.tsr -queryfile sample.tsq -CAfile root.pem -auth_level 2
openssl ts -reply -in sample.tsr -text | grep -E '^(Status:|Policy OID:|Hash Algorithm:|Time stamp:|Accuracy:|Nonce:)'
printf 'Numeric policy OID: '
python3 "$repo/ff_tsa_oid.py" sample.tsr
echo 'TSA synthetic exchange: OK (not approved; no real records)'
