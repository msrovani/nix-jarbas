#!/usr/bin/env bash
# nx1-helper-test.sh — bancada adversarial do helper root do anel NX.1.
#
# Exercita o script **real** gerado pelo módulo NixOS — o mesmo que a unit
# `nosd-nix-apply` executa, exposto em
# `nixosConfigurations.jarvis-lab.config.system.build.nosd-nix-apply` —
# sem systemd, sem root e sem `nixos-rebuild` de verdade:
#
#   * `nixos-rebuild` é um stub no PATH que só registra a chamada (build-vm /
#     build / switch) e o exit code;
#   * `install` (único ponto privilegiado: `-o root -g nosd`) é trocado por um
#     stub que registra o argv e copia o arquivo. É a **única** substituição no
#     script; realpath/contenção/symlink/parse/TTL/digest/HMAC rodam byte a byte
#     como no host.
#
# Uso:
#   scripts/nx1-helper-test.sh                       # extrai via nix eval
#   scripts/nx1-helper-test.sh --helper /nix/store/…/nosd-nix-apply
#
# Exit 0 = todos os cenários do anel passaram.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FLAKE="${NX1_FLAKE:-git+file://$REPO_ROOT}"
HELPER_ATTR="nixosConfigurations.jarvis-lab.config.system.build.nosd-nix-apply"

usage() {
  cat <<'EOF'
nx1-helper-test.sh — cenários adversariais no nosd-nix-apply real

  --helper PATH   script a testar (default: nix eval do jarvis-lab)
  --flake REF     flake de onde extrair o helper (default: git+file://<repo>)
  -h, --help      esta ajuda
EOF
}

HELPER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --helper) HELPER="${2:-}"; shift 2 ;;
    --flake) FLAKE="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "erro: opção desconhecida: $1" >&2; usage; exit 2 ;;
  esac
done

if [ -z "$HELPER" ]; then
  if ! command -v nix >/dev/null 2>&1; then
    echo "erro: sem --helper e sem nix no PATH (informe o script do ExecStart)" >&2
    exit 2
  fi
  echo "[..] realizando o helper de $FLAKE#$HELPER_ATTR"
  if ! HELPER="$(nix build --no-link --print-out-paths "$FLAKE#$HELPER_ATTR")"; then
    echo "erro: nix build falhou (o perfil jarvis-lab existe? ver flake.nix)" >&2
    exit 2
  fi
fi
# `nix eval` devolve o caminho da derivação; o script só existe depois de
# realizada (o build é local e barato: um writeShellScript).
if [ ! -f "$HELPER" ] && command -v nix-store >/dev/null 2>&1; then
  echo "[..] realizando a derivação do helper"
  nix-store --realise "$HELPER" >/dev/null || { echo "erro: nix-store --realise falhou: $HELPER" >&2; exit 2; }
fi
[ -f "$HELPER" ] || { echo "erro: helper não encontrado: $HELPER" >&2; exit 2; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/nx1-helper.XXXXXX")" || exit 2
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

WORK="$TMP/work"
MANAGED="$WORK/etc/ai-managed.nix"
SECRET="$WORK/secret/aether-hitl"
DATA=""

# ── stubs ────────────────────────────────────────────────────────────────────
mkdir -p "$TMP/bin"
cat >"$TMP/bin/nixos-rebuild" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"${NX1_TEST_REBUILD_LOG:?}"
exit "${NX1_TEST_REBUILD_STATUS:-0}"
STUB

cat >"$TMP/bin/dev-install" <<'STUB'
#!/usr/bin/env bash
# Stub do `install` real (o original exige root e o grupo `nosd`).
printf '%s\n' "$*" >>"${NX1_TEST_INSTALL_LOG:?}"
src=""
dst=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-g|-m|--owner|--group|--mode) shift 2 ;;
    -*) shift ;;
    *)
      if [ -z "$src" ]; then src="$1"; else dst="$1"; fi
      shift
      ;;
  esac
done
[ -n "$src" ] && [ -n "$dst" ] || { echo "dev-install: argv inesperado" >&2; exit 9; }
cp -- "$src" "$dst"
STUB
chmod +x "$TMP/bin/nixos-rebuild" "$TMP/bin/dev-install"
# Shebang portável: no sandbox do Nix não existe `/usr/bin/env`.
BASH_BIN="${BASH:-$(command -v bash)}"
for stub in nixos-rebuild dev-install; do
  sed -i "1s|.*|#!$BASH_BIN|" "$TMP/bin/$stub"
done

# ── script sob teste (só o `install` privilegiado é substituído) ─────────────
mkdir -p "$WORK"
INSTALL_REAL="$(grep -oE '/nix/store/[a-z0-9]+-coreutils[^/]*/bin/install' "$HELPER" | head -n1)"
if [ -z "$INSTALL_REAL" ]; then
  echo "erro: não achei o \`install\` do coreutils no helper ($HELPER)" >&2
  exit 2
fi
# Fora de $WORK: `reset_case` recria a árvore a cada cenário.
sed "s#$INSTALL_REAL#$TMP/bin/dev-install#g" "$HELPER" >"$TMP/apply.sh"
grep -qF "$TMP/bin/dev-install" "$TMP/apply.sh" || { echo "erro: substituição do install falhou" >&2; exit 2; }
echo "[..] helper: $HELPER"
echo "[..] install: $INSTALL_REAL -> stub (registra argv)"

# ── contadores/assertivas ────────────────────────────────────────────────────
pass=0
fail=0
skip=0
ok() { printf '[ok]    %s\n' "$*"; pass=$((pass + 1)); }
bad() { printf '[FALHA] %s\n' "$*"; fail=$((fail + 1)); }
skipped() { printf '[pulado] %s\n' "$*"; skip=$((skip + 1)); }

check_exit() { # $1=code $2=esperado $3=nome
  if [ "$1" = "$2" ]; then ok "$3"; else bad "$3 (exit $1, esperado $2)"; sed 's/^/      | /' "$WORK/log/out"; fi
}
check_grep() { # $1=arquivo $2=trecho $3=nome
  if [ -f "$1" ] && grep -qF -- "$2" "$1"; then ok "$3"; else bad "$3 (não achei '$2' em ${1#"$TMP"/})"; fi
}
check_not_grep() { # $1=arquivo $2=trecho $3=nome
  if [ ! -f "$1" ]; then ok "$3"; elif grep -qF -- "$2" "$1"; then bad "$3 (achei '$2' em ${1#"$TMP"/})"; else ok "$3"; fi
}
check_line() { # $1=arquivo $2=linha exata $3=nome
  if [ -f "$1" ] && grep -qx -- "$2" "$1"; then ok "$3"; else bad "$3 (linha '$2' ausente)"; fi
}
check_exists() { # $1=caminho $2=nome
  if [ -e "$1" ]; then ok "$2"; else bad "$2 (não existe ${1#"$TMP"/})"; fi
}
check_absent() { # $1=caminho $2=nome
  if [ -e "$1" ]; then bad "$2 (existe ${1#"$TMP"/})"; else ok "$2"; fi
}

reset_case() {
  rm -rf "$WORK"
  mkdir -p "$WORK/data" "$WORK/etc" "$WORK/secret" "$WORK/log"
  DATA="$WORK/data"
  : >"$WORK/log/rebuild"
  : >"$WORK/log/install"
  printf 'smoke-hitl-token\n' >"$SECRET"
}

# run_apply [VAR=valor ...] -> imprime o exit code
#
# HOME é um diretório do próprio cenário: no sandbox do Nix o default é
# `/homeless-shelter` e o `nix-instantiate` do helper tenta criar
# `/nix/var/nix/profiles` (permission denied); com HOME gravável ele usa o
# store chroot do build e o parse funciona igual ao host.
run_apply() {
  ( cd "$WORK" &&
    PATH="$TMP/bin:$PATH" env \
      HOME="$WORK" \
      NOSD_DATA_DIR="$DATA" \
      NOSD_AI_MANAGED_PATH="$MANAGED" \
      NX1_TEST_REBUILD_LOG="$WORK/log/rebuild" \
      NX1_TEST_INSTALL_LOG="$WORK/log/install" \
      NOSD_NIX_RECEIPT_SECRET_FILE="$SECRET" \
      "$@" bash "$TMP/apply.sh" ) >"$WORK/log/out" 2>&1
  printf '%s' "$?"
}

valid_nix() { printf '{ lib, pkgs, ... }:\n{\n  environment.systemPackages = [ ];\n}\n' >"$1"; }
apply_request() { printf 'staging=%s\ntarget=%s\nts=%s\n' "$1" "$MANAGED" "$(date +%s)" >"$DATA/nix-apply.request"; }
digest_of() { sha256sum -- "$1" | cut -d' ' -f1; }

# `python3` do próprio helper (o verificador de recibo já depende dele).
PY_HELPER="$(grep -oE '/nix/store/[a-z0-9]+-python3[^/]*/bin/python3' "$HELPER" | head -n1)"

hmac_hex() { # $1=segredo $2=mensagem
  if [ -n "$PY_HELPER" ] && [ -x "$PY_HELPER" ]; then
    "$PY_HELPER" -c 'import hashlib,hmac,sys;print(hmac.new(sys.argv[1].encode(),sys.argv[2].encode(),hashlib.sha256).hexdigest())' "$1" "$2"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import hashlib,hmac,sys;print(hmac.new(sys.argv[1].encode(),sys.argv[2].encode(),hashlib.sha256).hexdigest())' "$1" "$2"
  elif command -v openssl >/dev/null 2>&1; then
    printf '%s' "$2" | openssl dgst -sha256 -hmac "$1" -r | cut -d' ' -f1
  else
    return 1
  fi
}
HAS_HMAC=0
hmac_hex x y >/dev/null 2>&1 && HAS_HMAC=1

CERT="$(printf 'ab%.0s' $(seq 1 32))" # 64 hex (cert_digest do S0)

echo
echo "── anel desarmado e validação do pedido ──────────────────────────────────"

# 1. ring desarmado: pedido ignorado, nada escrito
reset_case
valid_nix "$DATA/staging.nix"
apply_request "$DATA/staging.nix"
code=$(run_apply)
check_exit "$code" 0 "ring desarmado: pedido ignorado (exit 0)"
check_grep "$WORK/log/out" "ring Nix desarmado" "ring desarmado: log do kill switch"
check_absent "$DATA/nix-apply.request" "ring desarmado: request removido"
check_absent "$MANAGED" "ring desarmado: alvo não escrito"
check_not_grep "$WORK/log/rebuild" "build" "ring desarmado: nenhum nixos-rebuild"

# 2. request sem staging
reset_case
printf 'target=%s\nts=%s\n' "$MANAGED" "$(date +%s)" >"$DATA/nix-apply.request"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "request sem staging: fail-closed"
check_grep "$WORK/log/out" "missing staging" "request sem staging: motivo no journal"

# 3. staging inexistente
reset_case
apply_request "$DATA/nao-existe.nix"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "staging inexistente: fail-closed"
check_grep "$WORK/log/out" "staging não é arquivo regular" "staging inexistente: motivo no journal"

# 4. staging symlink
reset_case
valid_nix "$DATA/real.nix"
ln -s "$DATA/real.nix" "$DATA/link.nix"
apply_request "$DATA/link.nix"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "staging symlink: recusado"
check_grep "$WORK/log/out" "symlink" "staging symlink: motivo no journal"
check_absent "$MANAGED" "staging symlink: alvo não escrito"

# 5. staging fora de $DATA (../)
reset_case
valid_nix "$WORK/fora.nix"
apply_request "$WORK/fora.nix"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "staging fora de \$DATA: recusado"
check_grep "$WORK/log/out" "fora de" "staging fora de \$DATA: motivo no journal"

# 6. staging que não faz parse
reset_case
printf '{ lib, pkgs, ... }: {\n  broken = \n' >"$DATA/ruim.nix"
apply_request "$DATA/ruim.nix"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "staging inválido: parse recusado"
check_grep "$WORK/log/out" "parse" "staging inválido: motivo no journal"
check_absent "$MANAGED" "staging inválido: alvo não escrito"

echo
echo "── fase 1: build sem ativação ────────────────────────────────────────────"

# 7. fase 1: copia, build-vm + build, sem switch
reset_case
valid_nix "$DATA/staging.nix"
apply_request "$DATA/staging.nix"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 0 "fase 1: build conclui sem ativar"
check_grep "$MANAGED" "environment.systemPackages" "fase 1: staging copiado para o alvo"
check_grep "$WORK/log/install" "-o root -g nosd -m 0640" "fase 1: install mantém owner/grupo/modo"
check_line "$WORK/log/rebuild" "build-vm" "fase 1: build-vm chamado"
check_line "$WORK/log/rebuild" "build" "fase 1: build chamado"
check_not_grep "$WORK/log/rebuild" "switch" "fase 1: switch NÃO chamado"
check_absent "$DATA/nix-apply.request" "fase 1: request consumido"
check_grep "$WORK/log/out" "aguarda nix-confirm.request" "fase 1: anuncia a espera pela Fase 2"

echo
echo "── fase 2: confirmação, digest e recibo HMAC ─────────────────────────────"

prepare_phase2() { # $1=conteúdo do confirm (ts já incluído pelo chamador)
  reset_case
  valid_nix "$DATA/staging.nix"
  cp -- "$DATA/staging.nix" "$MANAGED"
  printf '%s' "$1" >"$DATA/nix-confirm.request"
  apply_request "$DATA/staging.nix"
}

DIGEST=""
prepare_confirmed() { # monta confirm com ts agora e verdict_digest correto
  reset_case
  valid_nix "$DATA/staging.nix"
  cp -- "$DATA/staging.nix" "$MANAGED"
  DIGEST="$(digest_of "$MANAGED")"
  apply_request "$DATA/staging.nix"
}

# 8. confirm expirado
prepare_confirmed
printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\n' \
  "$(($(date +%s) - 601))" "$CERT" "$DIGEST" "$DIGEST" >"$DATA/nix-confirm.request"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "confirm expirado (TTL 600 s): recusado"
check_grep "$WORK/log/out" "expirado" "confirm expirado: motivo no journal"
check_not_grep "$WORK/log/rebuild" "switch" "confirm expirado: switch NÃO chamado"

# 9. verdict_digest != sha256(alvo)
prepare_confirmed
printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\n' \
  "$(date +%s)" "$CERT" "$DIGEST" "$(printf '00%.0s' $(seq 1 32))" >"$DATA/nix-confirm.request"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "verdict_digest divergente: recusado"
check_grep "$WORK/log/out" "não bate com sha256" "verdict_digest divergente: motivo no journal"
check_not_grep "$WORK/log/rebuild" "switch" "verdict_digest divergente: switch NÃO chamado"

# 10. verdict != Act / effect_allowed != true
prepare_confirmed
printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Propose\neffect_allowed=false\n' \
  "$(date +%s)" "$CERT" "$DIGEST" "$DIGEST" >"$DATA/nix-confirm.request"
code=$(run_apply NOSD_NIX_RING=1)
check_exit "$code" 1 "verdict != Act: recusado"
check_grep "$WORK/log/out" "sem recibo AETHER válido" "verdict != Act: motivo no journal"
check_not_grep "$WORK/log/rebuild" "switch" "verdict != Act: switch NÃO chamado"

if [ "$HAS_HMAC" = "1" ]; then
  # 11. sem receipt_mac (anel armado exige recibo)
  prepare_confirmed
  printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\n' \
    "$(date +%s)" "$CERT" "$DIGEST" "$DIGEST" >"$DATA/nix-confirm.request"
  code=$(run_apply NOSD_NIX_RING=1)
  check_exit "$code" 1 "receipt_mac ausente: recusado"
  check_grep "$WORK/log/out" "receipt_mac ausente" "receipt_mac ausente: motivo no journal"

  CANON="aether.receipt/1|42|DeepFocus|$CERT|$DIGEST|Act|true"

  # 12. MAC de outro segredo
  prepare_confirmed
  printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\nreceipt_mac=%s\nreceipt_canonical=%s\n' \
    "$(date +%s)" "$CERT" "$DIGEST" "$DIGEST" "$(hmac_hex segredo-errado "$CANON")" "$CANON" >"$DATA/nix-confirm.request"
  code=$(run_apply NOSD_NIX_RING=1)
  check_exit "$code" 1 "receipt_mac de outro segredo: recusado"
  check_grep "$WORK/log/out" "receipt_mac inválido" "receipt_mac de outro segredo: motivo no journal"
  check_not_grep "$WORK/log/rebuild" "switch" "receipt_mac inválido: switch NÃO chamado"

  # 13. MAC válido, mas cobrindo outro artefato
  prepare_confirmed
  OUTRO="$(printf 'cd%.0s' $(seq 1 32))"
  CANON_OUTRO="aether.receipt/1|42|DeepFocus|$CERT|$OUTRO|Act|true"
  printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\nreceipt_mac=%s\nreceipt_canonical=%s\n' \
    "$(date +%s)" "$CERT" "$DIGEST" "$DIGEST" "$(hmac_hex "$(cat "$SECRET")" "$CANON_OUTRO")" "$CANON_OUTRO" >"$DATA/nix-confirm.request"
  code=$(run_apply NOSD_NIX_RING=1)
  check_exit "$code" 1 "recibo cobre outro conteúdo: recusado"
  check_grep "$WORK/log/out" "recibo cobre outro conteúdo" "recibo cobre outro conteúdo: motivo no journal"

  # 14. recibo válido -> switch
  prepare_confirmed
  printf 'ts=%s\ncert_digest=%s\nstaging_digest=%s\nverdict_digest=%s\nverdict=Act\neffect_allowed=true\nreceipt_mac=%s\nreceipt_canonical=%s\n' \
    "$(date +%s)" "$CERT" "$DIGEST" "$DIGEST" "$(hmac_hex "$(cat "$SECRET")" "$CANON")" "$CANON" >"$DATA/nix-confirm.request"
  code=$(run_apply NOSD_NIX_RING=1)
  check_exit "$code" 0 "recibo válido: Fase 2 executa o switch"
  check_grep "$WORK/log/out" "recibo conferido (HMAC ok" "recibo válido: HMAC conferido no helper"
  check_line "$WORK/log/rebuild" "switch" "recibo válido: switch chamado"
  check_absent "$DATA/nix-apply.request" "recibo válido: request consumido"
  check_absent "$DATA/nix-confirm.request" "recibo válido: confirm consumido"
else
  for nome in "receipt_mac ausente" "receipt_mac de outro segredo" "recibo cobre outro conteúdo" "recibo válido"; do
    skipped "$nome (sem python3 nem openssl para calcular HMAC)"
  done
fi

echo
total=$((pass + fail))
printf '%d verificações: %d ok, %d falha(s), %d pulada(s)\n' "$total" "$pass" "$fail" "$skip"
[ "$fail" -eq 0 ]
