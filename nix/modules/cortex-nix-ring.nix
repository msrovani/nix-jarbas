# cortex-nix-ring.nix — anel declarativo NX.1 two-phase (JARBAS).
#
# AUTORIDADE ÚNICA (2026-11-29): este arquivo é o **único** consumidor
# privilegiado do anel — só ele define `nosd-nix-apply`, `nosd-nix-rollback`
# e os watchers de `/var/lib/nosd/nix-{apply,confirm,rollback}.request`.
# O único produtor autorizado desses request files é
# `python/jarbas_system0/nix_ring_gate.py` (propose_and_stage / confirm_switch /
# request_rollback). `module/cortex-nix-ring.nix` é apenas um re-export e
# `scripts/nx-ring.py` é um shim de CLI: nenhum dos dois carrega lógica.
#
# Modelo portado do NiX-AIOS (2f18f2a), adaptado para nix-jarbas:
# - o agente/daemon NÃO executa nixos-rebuild; ele escreve request files em
#   /var/lib/nosd.
# - systemd.path units observam nix-{apply,confirm,rollback}.request.
# - helpers root (oneshot) fazem build/switch/rollback.
# - Fase 1 (apply): realpath dentro de $DATA, cópia atômica com owner/modo e
#   `nixos-rebuild build` — **sem ativação**. `nixos-rebuild test` rodava
#   `system.activationScripts` como root antes de qualquer veredito (V-01).
# - Fase 2 (confirm): só roda `nixos-rebuild switch` com nix-confirm.request
#   válido (TTL 600s), recibo de veredito AETHER (verdict_digest ==
#   sha256(ai-managed.nix), verdict=Act, effect_allowed=true) e, quando o anel
#   está armado, `receipt_mac` conferido por HMAC no próprio root (V-03/V-09).
#
# Defaults fail-closed: armRing=false, buildVmFirst=true, twoPhase=true.
{ config, lib, pkgs, ... }:
let
  cfg = config.services.jarbasCortexRing;
  dataDir = cfg.stateDir;
  managedFile = cfg.managedFile;

  # Fixo de propósito: `imports` é avaliado antes das opções (mesmo motivo do
  # módulo legado). Quem mudar `managedFile` importa o arquivo por conta própria.
  defaultManaged = "/etc/nixos/ai-managed.nix";

  # Recibo obrigatório quando o anel está armado e em two-phase; a opção
  # sobrepõe explicitamente (inclusive para desligar em laboratório).
  requireReceiptMac =
    if cfg.requireReceiptMac == null then (cfg.twoPhase && cfg.armRing) else cfg.requireReceiptMac;

  # Verificador do recibo: o helper root recomputa o HMAC sobre a string
  # canônica assinada pela borda. O gate grava `receipt_canonical=` junto do
  # `receipt_mac=` justamente para que quem tem o segredo possa conferir.
  verifyReceipt = pkgs.writeText "nosd-verify-receipt.py" ''
    import hashlib
    import hmac
    import os
    import subprocess
    import sys
    import tempfile

    confirm_path, secret_path = sys.argv[1], sys.argv[2]
    pubkey_path = sys.argv[3] if len(sys.argv) > 3 else ""
    fields = {}
    try:
        with open(confirm_path, "r", encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep:
                    fields[key] = value
    except OSError as exc:
        print(f"confirm unreadable: {exc}", file=sys.stderr)
        sys.exit(3)

    canonical = fields.get("receipt_canonical", "")
    mac = fields.get("receipt_mac", "")
    if not canonical or not mac:
        print("missing receipt_canonical/receipt_mac", file=sys.stderr)
        sys.exit(3)

    try:
        with open(secret_path, "r", encoding="utf-8") as handle:
            secret = handle.read().strip()
    except OSError as exc:
        print(f"receipt secret unreadable: {exc}", file=sys.stderr)
        sys.exit(4)
    if not secret:
        print("receipt secret empty", file=sys.stderr)
        sys.exit(4)

    # O HMAC v1 cobre o canônico de 7 campos; a assinatura v2 cobre o de 10.
    hmac_canonical = fields.get("receipt_canonical_v1", canonical)
    expected = hmac.new(
        secret.encode("utf-8"), hmac_canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, mac.strip().lower()):
        print("receipt_mac mismatch", file=sys.stderr)
        sys.exit(5)

    parts = canonical.split("|")
    if len(parts) == 10 and parts[0] == "aether.receipt/2":
        # Assinatura humana Ed25519: chave pública root-only, separada do
        # token HITL que o agente conhece. Sem ela, recibo v2 é recusado.
        if not pubkey_path or not os.path.isfile(pubkey_path):
            print("receipt v2 exige chave pública root-only", file=sys.stderr)
            sys.exit(6)
        sig = fields.get("receipt_sig", "").strip().lower()
        try:
            signature = bytes.fromhex(sig)
        except ValueError:
            print("receipt_sig não é hex", file=sys.stderr)
            sys.exit(6)
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "canonical.bin")
            sigfile = os.path.join(tmp, "canonical.sig")
            with open(data, "wb") as handle:
                handle.write(canonical.encode("utf-8"))
            with open(sigfile, "wb") as handle:
                handle.write(signature)
            try:
                ok = subprocess.run(
                    [os.environ.get("JARBAS_OPENSSL_BIN", "openssl"),
                     "pkeyutl", "-verify", "-rawin", "-pubin",
                     "-inkey", pubkey_path, "-in", data, "-sigfile", sigfile],
                    capture_output=True, check=False,
                ).returncode == 0
            except OSError:
                ok = False
        if not ok:
            print("receipt_sig Ed25519 inválida", file=sys.stderr)
            sys.exit(6)
        if parts[7] != "255":
            print("receipt v2 com authority != 255", file=sys.stderr)
            sys.exit(7)
        if parts[5] != fields.get("verdict") or parts[6] != fields.get("effect_allowed"):
            print("receipt v2 divergente do veredito", file=sys.stderr)
            sys.exit(7)
        try:
            ts = int(parts[8])
            now = int(__import__("time").time())
            if ts > now or now - ts > 600:
                print("receipt v2 com ts inválido", file=sys.stderr)
                sys.exit(7)
        except ValueError:
            print("receipt v2 com ts não numérico", file=sys.stderr)
            sys.exit(7)
        print(f"v2-assinado authority=255 ts={ts}", file=sys.stderr)
    elif len(parts) == 7 and parts[0] == "aether.receipt/1":
        print("v1-hmac", file=sys.stderr)
    else:
        print("receipt canonical malformed", file=sys.stderr)
        sys.exit(6)

    # 5º campo = artifact_digest (ou "none"); o helper confere contra o alvo.
    print(parts[4])
  '';

  # Auditoria 2026-11-30 (B-01/F1): o gate Python aceitava `#` dentro de
  # strings ''...'' como comentário e só inspecionava LHS. O helper root
  # revalida o fragmento com um léxidor que respeita ''...''/""" e com uma
  # allowlist estrita de atributos. É defesa em profundidade: o produtor
  # continua sendo o único gerador legítimo, mas um request forjado no
  # diretório do grupo não chega a `install`/`nixos-rebuild` como root.
  validateFragment = pkgs.writeText "nosd-validate-fragment.py" ''
    import sys

    path = sys.argv[1]
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        print(f"staging unreadable: {exc}", file=sys.stderr)
        sys.exit(3)
    if not text.strip() or len(text.encode("utf-8")) > 256 * 1024:
        print("staging empty or too large", file=sys.stderr)
        sys.exit(4)

    # Comment stripper que entende strings Nix de duas aspas simples (S2) e
    # aspas duplas — era exatamente o bug original do gate Python.
    S2 = "'" * 2
    out = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if text.startswith(S2, i):
            end = i + 2
            while end < n and not text.startswith(S2, end):
                end += 2 if text[end] == "\\" else 1
            out.append(text[i:min(end + 2, n)])
            i = min(end + 2, n)
            continue
        if text[i] == '"':
            end = i + 1
            while end < n and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            out.append(text[i:min(end + 1, n)])
            i = min(end + 1, n)
            continue
        if text[i] == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        out.append(text[i])
        i += 1
    flat = "".join(out)

    # Lambda header detection (Forma A e B)
    stripped = flat
    if stripped.lstrip().startswith("{"):
        depth = 0
        j = stripped.index("{")
        k = j
        while k < len(stripped):
            if stripped[k] == "{":
                depth += 1
            elif stripped[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if k + 1 < len(stripped) and stripped[k + 1:k + 2] == ":":
            args_content = stripped[j + 1 : k].strip()
            for arg in args_content.split(","):
                arg_s = arg.strip()
                if not arg_s or arg_s == "...":
                    continue
                base = arg_s.split("?")[0].strip()
                if not base or not base.replace("_", "").replace("'", "").replace("-", "").isalnum():
                    print(f"lambda header: arg invalido: {arg_s}", file=sys.stderr)
                    sys.exit(6)
            stripped = stripped[k + 2 :].lstrip()
    else:
        for ident_len in range(1, min(64, len(stripped))):
            if stripped[ident_len] == ":":
                candidate = stripped[:ident_len].strip()
                if candidate and candidate.replace("_", "").replace("-", "").replace("'", "").isalnum():
                    stripped = stripped[ident_len + 1 :].lstrip()
                break

    if not stripped.lstrip().startswith("{"):
        print("staging nao e um attrset de modulo NixOS", file=sys.stderr)
        sys.exit(6)

    lowered = stripped.lstrip().lower()

    deny = (
        "system.activationscripts", "nixos-rebuild", "switch",
        "systemd.services", "security.", "nix.", "nixpkgs.config.",
        "users.users.root", "filesystems.", "disko.", "boot.loader",
        "networking.hostid", "builtins.readfile", "builtins.exec",
        "builtins.fetch", "scopedimport", "import ",
    )
    for token in deny:
        if token in lowered:
            print(f"denied token in staging: {token}", file=sys.stderr)
            sys.exit(5)

    allowed = (
        "environment.systempackages", "boot.kernelmodules",
        "hardware.firmware", "services.nosd",
        "jarbas.cortexring.models",
    )
    for line in stripped.lstrip().splitlines():
        if "=" not in line:
            continue
        lhs = line.split("=", 1)[0].strip().strip("{}; ").lower()
        if not lhs:
            continue
        parts = [p.strip().strip('"') for p in lhs.split(".")]
        if not parts or not all(p.replace("_", "").isalnum() for p in parts):
            print(f"unsupported attribute path: {lhs}", file=sys.stderr)
            sys.exit(6)
        if not any(lhs.startswith(prefix) for prefix in allowed):
            print(f"attribute not in allowlist: {lhs}", file=sys.stderr)
            sys.exit(6)
  '';

  # Auditoria 2026-11-30 (B-03): rollback assinado. A borda não emite
  # veredito para rollback, então o gate assina com o mesmo segredo do
  # recibo. `touch` manual não tem MAC e é recusado quando o anel está armado.
  verifyRollback = pkgs.writeText "nosd-verify-rollback.py" ''
    import hashlib
    import hmac
    import sys

    req_path, secret_path = sys.argv[1], sys.argv[2]
    fields = {}
    try:
        with open(req_path, "r", encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep:
                    fields[key] = value
    except OSError as exc:
        print(f"rollback request unreadable: {exc}", file=sys.stderr)
        sys.exit(3)
    try:
        with open(secret_path, "r", encoding="utf-8") as handle:
            secret = handle.read().strip()
    except OSError as exc:
        print(f"receipt secret unreadable: {exc}", file=sys.stderr)
        sys.exit(4)
    if not secret:
        print("receipt secret empty", file=sys.stderr)
        sys.exit(4)

    canonical = fields.get("rollback_canonical", "")
    mac = fields.get("rollback_mac", "")
    if not canonical or not mac:
        print("missing rollback_canonical/rollback_mac", file=sys.stderr)
        sys.exit(5)
    expected = hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, mac.strip().lower()):
        print("rollback_mac mismatch", file=sys.stderr)
        sys.exit(5)

    parts = canonical.split("|")
    if len(parts) != 6 or parts[0] != "jarbas.rollback/1":
        print("rollback canonical malformed", file=sys.stderr)
        sys.exit(6)
    if (
        parts[1] != fields.get("ts", "")
        or parts[2] != fields.get("cert_digest", "")
        or parts[3] != fields.get("staging_digest", "")
        or parts[4] != fields.get("reason", "")
        or parts[5] != fields.get("nonce", "")
    ):
        print("rollback canonical diverges from request fields", file=sys.stderr)
        sys.exit(7)
  '';

  # Ledger de nonce do recibo v2: one-time dentro da janela de frescor.
  # Poda entradas mais velhas que o TTL e recusa nonce repetido.
  nonceLedger = pkgs.writeText "nosd-nonce-ledger.py" ''
    import sys

    path, nonce, now, ttl = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    kept = []
    seen = False
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) != 2:
                    continue
                try:
                    when = int(parts[0])
                except ValueError:
                    continue
                if 0 <= now - when <= ttl:
                    kept.append((when, parts[1]))
                    seen = seen or parts[1] == nonce
    except FileNotFoundError:
        pass
    if seen:
        print("nonce já consumido dentro da janela de frescor", file=sys.stderr)
        sys.exit(3)
    with open(path, "w", encoding="utf-8") as handle:
        for when, value in kept:
            handle.write(f"{when} {value}\n")
        handle.write(f"{now} {nonce}\n")
  '';

  # Lock e ledger de nonce FORA de $DATA: $DATA é 0770 root:nosd, logo um
  # membro do grupo podia criar um symlink em nix-apply.lock e fazer o root
  # truncar arquivo arbitrário (B-04). /run/lock/jarbas-nix é 0700 root:root.
  lockDir = "/run/lock/jarbas-nix";

  applyScript = pkgs.writeShellScript "nosd-nix-apply" ''
    set -euo pipefail
    DATA="''${NOSD_DATA_DIR:-${dataDir}}"
    REQ="$DATA/nix-apply.request"
    CONFIRM="$DATA/nix-confirm.request"
    # Fonte única do alvo: a env exportada pela unit. O `target=` do request é
    # ignorado (antes podia divergir de `managedFile`).
    TARGET="''${NOSD_AI_MANAGED_PATH:-${managedFile}}"
    BUILD_VM_FIRST=${if cfg.buildVmFirst then "1" else "0"}
    TWO_PHASE=${if cfg.twoPhase then "1" else "0"}
    REQUIRE_MAC="''${NOSD_NIX_REQUIRE_RECEIPT_MAC:-${if requireReceiptMac then "1" else "0"}}"
    LOCKDIR="${lockDir}"
    LEDGER="$LOCKDIR/used-receipts"
    CONFIRM_TTL=600

    log() {
      # journal (systemd captura stdout/stderr). Nunca escrever em arquivo que
      # o usuário sem privilégio controla: era canal de log injection (V-07).
      printf 'nosd-nix-ring[%s]: %s\n' "$$" "$*"
    }

    fail() {
      log "FAIL $*"
      rm -f "$REQ" "$CONFIRM"
      exit 1
    }

    # B-05: com o anel armado, two-phase é obrigatório. Desligar a Fase 2
    # desligava AETHER/HITL/MAC e fazia `switch` direto do apply request.
    if [ "$TWO_PHASE" != "1" ]; then
      log "FAIL two-phase desligado com anel armado - switch recusado"
      rm -f "$REQ" "$CONFIRM"
      exit 1
    fi

    [ -f "$REQ" ] || exit 0

    # S-06: ring desarmado por omissão. Pedido em dir world-writable não é confiável.
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - pedido ignorado"
      rm -f "$REQ"
      exit 0
    fi

    # B-04: lock root-only, fora de $DATA (sem symlink controlável pelo grupo).
    exec 9>"$LOCKDIR/nix-apply.lock"
    # Espera o lock em vez de desistir: sair com o request pendente fazia a
    # path unit re-disparar em loop até start-limit (A2.4b), e o anel ficava
    # surdo até `systemctl reset-failed`.
    if ! ${pkgs.util-linux}/bin/flock -w 900 9; then
      log "FAIL lock timeout - request preservado para o próximo disparo"
      exit 1
    fi
    # Outra invocação pode ter consumido o request enquanto esperávamos.
    [ -f "$REQ" ] || exit 0

    staging=$(${pkgs.gnugrep}/bin/grep -m1 '^staging=' "$REQ" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
    [ -n "$staging" ] || fail "missing staging"
    [ -f "$staging" ] || fail "staging não é arquivo regular"
    [ ! -L "$staging" ] || fail "staging é symlink - recusado"
    staging_real=$(${pkgs.coreutils}/bin/realpath -e -- "$staging") || fail "realpath do staging"
    case "$staging_real" in
      "$DATA"/*) ;;
      *) fail "staging fora de $DATA ($staging_real) - recusado" ;;
    esac

    if ! ${pkgs.nix}/bin/nix-instantiate --parse "$staging_real" >/dev/null 2>&1; then
      fail "parse $staging_real"
    fi
    # B-01/F1: revalidação defensiva no helper root (lexidor + allowlist).
    if ! ${pkgs.python3}/bin/python3 ${validateFragment} "$staging_real"; then
      fail "staging reprovado pela allowlist do helper root"
    fi

    ${pkgs.coreutils}/bin/mkdir -p "$(${pkgs.coreutils}/bin/dirname "$TARGET")"
    # install atômico já com owner/modo; falha de hardening aborta o apply.
    # Antes: chmod/chown com `|| true` deixavam o arquivo 0644/root:root em
    # silêncio e o sintoma aparecia longe da causa (A2.6a).
    ${pkgs.coreutils}/bin/install -o root -g nosd -m 0640 "$staging_real" "$TARGET" \
      || fail "install $staging_real -> $TARGET"
    log "copied $staging_real -> $TARGET"

    if command -v nixos-rebuild >/dev/null 2>&1; then
      if [ "$BUILD_VM_FIRST" = "1" ]; then
        log "build-vm (pre-switch)"
        ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild build-vm || fail "build-vm FAIL - switch abortado"
        log "build-vm OK"
      fi

      # Fase 1 NÃO ativa: `build` só constrói. `test` rodava o activation
      # script como root antes de veredito/HITL (V-01).
      if [ "$TWO_PHASE" = "1" ] && [ ! -f "$CONFIRM" ]; then
        log "fase 1: nixos-rebuild build (sem ativação; switch exige confirm + veredito AETHER)"
        ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild build || fail "build FAIL - switch abortado"
        rm -f "$REQ"
        log "build OK - aguarda nix-confirm.request (TTL ''${CONFIRM_TTL}s, veredito AETHER)"
        exit 0
      fi

      # Fase 2: exige confirm válido + recibo AETHER (e recibo HMAC se armado).
      if [ "$TWO_PHASE" = "1" ]; then
        cts=$(${pkgs.gnugrep}/bin/grep -m1 '^ts=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        now=$(${pkgs.coreutils}/bin/date +%s)
        if ! [[ "''${cts:-}" =~ ^[0-9]+$ ]]; then
          fail "confirm sem ts válido"
        fi
        if [ $((now - cts)) -gt "$CONFIRM_TTL" ]; then
          fail "confirm expirado (TTL ''${CONFIRM_TTL}s) - refaça confirm"
        fi
        # B-06: `ts` futuro era aceito (só `now-cts > TTL` era checado).
        if [ "$cts" -gt "$now" ]; then
          fail "confirm com ts no futuro - replay/recurso de relógio recusado"
        fi

        # B-06: single-use do recibo. O HMAC cobre o conteúdo, mas `ts` e
        # `nonce` não entram no canônico da borda; o ledger root-only impede
        # reaproveitar o mesmo recibo alterando apenas `ts`.
        if [ "$REQUIRE_MAC" = "1" ]; then
          receipt_canonical=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_canonical=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          [ -n "$receipt_canonical" ] || fail "receipt_canonical ausente para ledger"
          receipt_hash=$(printf '%s' "$receipt_canonical" | ${pkgs.coreutils}/bin/sha256sum | ${pkgs.coreutils}/bin/cut -d' ' -f1)
          if ${pkgs.gnugrep}/bin/grep -Fxq "$receipt_hash" "$LEDGER" 2>/dev/null; then
            fail "recibo já consumido (replay) - switch recusado"
          fi
        fi

        verdict_digest=$(${pkgs.gnugrep}/bin/grep -m1 '^verdict_digest=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        verdict=$(${pkgs.gnugrep}/bin/grep -m1 '^verdict=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        effect_allowed=$(${pkgs.gnugrep}/bin/grep -m1 '^effect_allowed=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)

        if [ -z "$verdict_digest" ] || [ "$verdict" != "Act" ] || [ "$effect_allowed" != "true" ]; then
          fail "confirm sem recibo AETHER válido (verdict_digest/verdict/effect_allowed)"
        fi

        target_hash=$(${pkgs.coreutils}/bin/sha256sum "$TARGET" | ${pkgs.coreutils}/bin/cut -d' ' -f1)
        if [ "$target_hash" != "$verdict_digest" ]; then
          fail "verdict_digest não bate com sha256($TARGET): expected=$verdict_digest got=$target_hash"
        fi

        if [ "$REQUIRE_MAC" = "1" ]; then
          receipt_mac=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_mac=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          receipt_canonical=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_canonical=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          receipt_schema=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_schema=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          [ -n "$receipt_mac" ] || fail "receipt_mac ausente (anel armado exige recibo)"
          [ -n "$receipt_canonical" ] || fail "receipt_canonical ausente"
          secret_file="''${NOSD_NIX_RECEIPT_SECRET_FILE:-''${CREDENTIALS_DIRECTORY:-}/nix-receipt}"
          pubkey_file="''${NOSD_NIX_RECEIPT_PUBKEY_FILE:-''${CREDENTIALS_DIRECTORY:-}/nix-receipt-pub}"
          artifact=$(${pkgs.python3}/bin/python3 ${verifyReceipt} "$CONFIRM" "$secret_file" "$pubkey_file") \
            || fail "receipt inválido (HMAC ou assinatura Ed25519) - switch abortado"
          [ "$artifact" != "none" ] || fail "recibo sem artifact_digest"
          if [ "$artifact" != "$verdict_digest" ]; then
            fail "recibo cobre outro conteúdo (artifact=$artifact verdict_digest=$verdict_digest)"
          fi
          log "recibo conferido (HMAC ok, artifact=$artifact)"

          # Replay intra-janela: mesmo recibo válido reapresentado em 60–600 s.
          # O TTL sozinho não basta; o nonce v2 é one-time (com poda por idade).
          if [ "$receipt_schema" = "aether.receipt/2" ]; then
            nonce_v2=$(printf '%s' "$receipt_canonical" | ${pkgs.coreutils}/bin/cut -d'|' -f10)
            [ -n "$nonce_v2" ] || fail "receipt v2 sem nonce"
            nonce_log="$DATA/used-nonces"
            if [ -e "$nonce_log" ]; then
              [ ! -L "$nonce_log" ] || fail "used-nonces é symlink - recusado"
              [ "$(${pkgs.coreutils}/bin/stat -c %u "$nonce_log")" = "0" ] \
                || fail "used-nonces não pertence a root - recusado"
            fi
            ${pkgs.python3}/bin/python3 ${nonceLedger} "$nonce_log" "$nonce_v2" "$now" "$CONFIRM_TTL" \
              || fail "receipt replay: nonce já consumido nesta janela"
            log "nonce v2 registrado em $nonce_log (one-time)"
          fi
        else
          log "WARN recibo não exigido (NOSD_NIX_REQUIRE_RECEIPT_MAC=0)"
        fi
        # Consome o recibo SOMENTE depois de todas as verificações.
        if [ "$REQUIRE_MAC" = "1" ]; then
          printf '%s\n' "$receipt_hash" >> "$LEDGER"
        fi
        log "fase 2: confirm válido (ts=$cts, verdict=Act, digest ok) - switch"
      fi

      if ! ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild switch; then
        log "switch FAIL - try: systemctl start nosd-nix-rollback OR nixos-rebuild --rollback"
        rm -f "$REQ" "$CONFIRM"
        exit 1
      fi
      log "switch OK"
    else
      log "nixos-rebuild absent - staging copied only"
    fi

    rm -f "$REQ" "$CONFIRM"
    log "done"
  '';

  rollbackScript = pkgs.writeShellScript "nosd-nix-rollback" ''
    set -euo pipefail
    DATA="''${NOSD_DATA_DIR:-${dataDir}}"
    REQ="$DATA/nix-rollback.request"
    REQUIRE_MAC="''${NOSD_NIX_REQUIRE_RECEIPT_MAC:-${if requireReceiptMac then "1" else "0"}}"
    LOCKDIR="${lockDir}"
    LEDGER="$LOCKDIR/used-rollbacks"
    log() { printf 'nosd-nix-ring-rollback[%s]: %s\n' "$$" "$*"; }
    fail() { log "FAIL $*"; rm -f "$REQ"; exit 1; }

    [ -f "$REQ" ] || exit 0
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - rollback ignorado"
      rm -f "$REQ"
      exit 0
    fi

    exec 9>"$LOCKDIR/nix-rollback.lock"
    if ! ${pkgs.util-linux}/bin/flock -w 900 9; then
      log "FAIL rollback lock timeout"
      exit 1
    fi
    [ -f "$REQ" ] || exit 0

    if [ "$REQUIRE_MAC" = "1" ]; then
      rts=$(${pkgs.gnugrep}/bin/grep -m1 '^ts=' "$REQ" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
      now=$(${pkgs.coreutils}/bin/date +%s)
      [[ "''${rts:-}" =~ ^[0-9]+$ ]] || fail "rollback sem ts válido"
      [ "$rts" -le "$now" ] || fail "rollback com ts no futuro"
      [ $((now - rts)) -le 600 ] || fail "rollback expirado (TTL 600s)"
      nonce=$(${pkgs.gnugrep}/bin/grep -m1 '^nonce=' "$REQ" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
      [ -n "$nonce" ] || fail "rollback sem nonce"
      if ${pkgs.gnugrep}/bin/grep -Fxq "$nonce" "$LEDGER" 2>/dev/null; then
        fail "rollback replay (nonce já consumido)"
      fi
      secret_file="''${NOSD_NIX_RECEIPT_SECRET_FILE:-''${CREDENTIALS_DIRECTORY:-}/nix-receipt}"
      ${pkgs.python3}/bin/python3 ${verifyRollback} "$REQ" "$secret_file" \
        || fail "rollback_mac inválido - rollback recusado"
      printf '%s\n' "$nonce" >> "$LEDGER"
      log "rollback autenticado (HMAC ok, nonce consumido)"
    else
      log "WARN rollback sem MAC exigido (NOSD_NIX_REQUIRE_RECEIPT_MAC=0)"
    fi

    log "rollback requested"
    if command -v nixos-rebuild >/dev/null 2>&1; then
      if ! ${pkgs.coreutils}/bin/timeout 600 nixos-rebuild --rollback; then
        log "rollback FAIL"
        rm -f "$REQ"
        exit 1
      fi
      log "rollback OK"
    else
      log "nixos-rebuild absent"
      rm -f "$REQ"
      exit 1
    fi
    rm -f "$REQ"
    log "done"
  '';
in
{
  # A superfície gerenciada só entra no sistema se existir; o anel a cria no
  # primeiro apply (seed em nix/modules/ai-managed.nix, copiado pelo deploy).
  imports = lib.optional (builtins.pathExists defaultManaged) defaultManaged;

  options.services.jarbasCortexRing = {
    enable = lib.mkEnableOption "Anel declarativo NX.1 two-phase com gate AETHER";

    stateDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/nosd";
      description = "Diretório de estado/request files do anel (NOSD_DATA_DIR).";
    };

    managedFile = lib.mkOption {
      type = lib.types.str;
      default = "/etc/nixos/ai-managed.nix";
      description = "Arquivo Nix gerenciado pelo anel (target fixo).";
    };

    armRing = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Arma o ring (S-06). Exporta NOSD_NIX_RING=1 para helpers e daemon.";
    };

    buildVmFirst = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Roda nixos-rebuild build-vm antes de build/switch; aborta em falha.";
    };

    twoPhase = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Fase 1 build (sem ativação) + Fase 2 switch só com nix-confirm.request válido + recibo AETHER.";
    };

    requireReceiptMac = lib.mkOption {
      type = lib.types.nullOr lib.types.bool;
      default = null;
      description = ''
        Exige `receipt_mac` verificado no helper root. `null` (default) liga
        quando `armRing && twoPhase`; `false` só é aceitável em laboratório e
        emite WARN no journal.
      '';
    };

    receiptSecretFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        Arquivo root-only com o segredo HMAC do recibo (o mesmo
        `AETHER_HITL_TOKEN` da borda). Vai para a unit via LoadCredential e
        aparece em `$CREDENTIALS_DIRECTORY/nix-receipt`. Sem ele, anel armado
        com two-phase recusa a Fase 2 (fail-closed, nunca degrada em silêncio).
      '';
    };

    receiptPublicKeyFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        Chave pública Ed25519 do assinante humano (separada do token do
        agente). Quando configurada, o helper exige `receipt_sig` válida
        sobre o canônico `aether.receipt/2` antes do `switch`.
      '';
    };

    nixPath = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        NIX_PATH explícito injetado no environment de `nosd-nix-apply` e
        `nosd-nix-rollback`. Unidades systemd rodam com ambiente limpo —
        `nix.nixPath` não é herdado. Ex.: "nixpkgs=/nix/store/…:nixos-config=/etc/nixos/configuration.nix".
        `null` (default) mantém o live ISO puro, sem injetar nada.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    # B-05: falha de avaliação, não de runtime — anel armado sem two-phase
    # desligaria AETHER/HITL/MAC e faria switch direto (audit 2026-11-30).
    assertions = [
      {
        assertion = !(cfg.armRing && !cfg.twoPhase);
        message = "services.jarbasCortexRing: armRing=true exige twoPhase=true";
      }
    ];

    # A2.5e: o diretório do anel é declarado por alguém — antes o produtor
    # fazia `mkdir` em /var/lib (root:root 0755) e estourava PermissionError.
    # Grupo do anel (idempotente: convive com definição de gid pelo host).
    users.groups.nosd = { };

    systemd.tmpfiles.rules = [
      # 0770: o produtor (gate) roda como usuário no grupo nosd e precisa
      # criar staging/request files; root também escreve. Nunca world-writable.
      "d ${cfg.stateDir} 0770 root nosd -"
      # B-04/B-06: lock e ledgers são root-only e fora de $DATA.
      "d ${lockDir} 0700 root root -"
      "f ${lockDir}/used-receipts 0600 root root - -"
      "f ${lockDir}/used-rollbacks 0600 root root - -"
      # v2: nonce one-time (root-owned; o helper valida owner e symlink).
      "f ${cfg.stateDir}/used-nonces 0600 root root - -"
    ];

    # O `ExecStart` da unit é só o caminho do script: `nix eval` não instancia
    # a derivação. Expor em `system.build` é o que permite
    #   nix build .#nixosConfigurations.<host>.config.system.build.nosd-nix-apply
    # realizar e exercitar o script real antes de tocar no metal.
    system.build.nosd-nix-apply = applyScript;

    systemd.paths.nosd-nix-apply = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        # A Fase 2 é disparada pela escrita do nix-confirm.request; sem
        # observá-lo o switch nunca acordava (só `systemctl start` manual).
        PathExists = [
          "${cfg.stateDir}/nix-apply.request"
          "${cfg.stateDir}/nix-confirm.request"
        ];
        Unit = "nosd-nix-apply.service";
      };
    };

    systemd.paths.nosd-nix-rollback = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        PathExists = "${cfg.stateDir}/nix-rollback.request";
        Unit = "nosd-nix-rollback.service";
      };
    };

    # mkMerge + mkIf no valor: sem `services.nosd` no sistema nenhuma unit
    # `nosd.service` vazia é criada (um mkIf no atributo interno, como no
    # esboço portado, ainda materializava a unit sem ExecStart).
    systemd.services = lib.mkMerge [
      {
        nosd-nix-apply = {
          description = "Apply nosd staging -> ai-managed.nix (build/switch two-phase)";
          after = [ "local-fs.target" ];
          path = [
            config.system.build.nixos-rebuild
            pkgs.nix
            pkgs.util-linux
            pkgs.coreutils
            pkgs.gnugrep
            pkgs.python3
            pkgs.openssl
          ];
          environment = {
            NOSD_DATA_DIR = cfg.stateDir;
            NOSD_AI_MANAGED_PATH = cfg.managedFile;
          } // lib.optionalAttrs cfg.armRing {
            NOSD_NIX_RING = "1";
          } // lib.optionalAttrs cfg.twoPhase {
            NOSD_NIX_TWO_PHASE = "1";
          } // lib.optionalAttrs requireReceiptMac {
            NOSD_NIX_REQUIRE_RECEIPT_MAC = "1";
          } // lib.optionalAttrs (cfg.nixPath != null) {
            NIX_PATH = cfg.nixPath;
          };
          # O `nixos-rebuild switch` da Fase 2 ativa novas units systemd; sem
          # estas flags o switch tentaria reiniciar/interrumpir o próprio
          # helper oneshot no meio da troca de geração.
          restartIfChanged = false;
          stopIfChanged = false;
          # Um oneshot que sai 0 sem processar (lock) fazia a path unit
          # re-disparar em loop até start-limit; o flock agora espera e o
          # rate limit de start não derruba a unit numa rajada legítima.
          unitConfig.StartLimitIntervalSec = 0;
          serviceConfig = {
            Type = "oneshot";
            ExecStart = "${applyScript}";
            Nice = 5;
            # B-13: sandbox conservador do helper root. Não usamos
            # ProtectSystem=strict porque `nixos-rebuild` precisa escrever
            # em /nix e /etc; even assim o helper deixa de ser totalmente
            # irrestrito (systemd 255+).
            NoNewPrivileges = true;
            PrivateTmp = true;
            ProtectHome = true;
            ProtectKernelTunables = true;
            ProtectKernelModules = true;
            ProtectControlGroups = true;
            RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_INET6" ];
            UMask = "0077";
          } // lib.optionalAttrs (cfg.receiptSecretFile != null || cfg.receiptPublicKeyFile != null) {
            LoadCredential =
              lib.optional (cfg.receiptSecretFile != null) "nix-receipt:${cfg.receiptSecretFile}"
              ++ lib.optional (cfg.receiptPublicKeyFile != null) "nix-receipt-pub:${cfg.receiptPublicKeyFile}";
          };
        };

        nosd-nix-rollback = {
          description = "nixos-rebuild --rollback when nix-rollback.request exists";
          path = [ config.system.build.nixos-rebuild pkgs.nix pkgs.util-linux pkgs.coreutils ];
          environment = {
            NOSD_DATA_DIR = cfg.stateDir;
          } // lib.optionalAttrs cfg.armRing {
            NOSD_NIX_RING = "1";
          } // lib.optionalAttrs requireReceiptMac {
            NOSD_NIX_REQUIRE_RECEIPT_MAC = "1";
          } // lib.optionalAttrs (cfg.nixPath != null) {
            NIX_PATH = cfg.nixPath;
          };
          restartIfChanged = false;
          stopIfChanged = false;
          serviceConfig = {
            Type = "oneshot";
            ExecStart = "${rollbackScript}";
            Nice = 5;
            NoNewPrivileges = true;
            PrivateTmp = true;
            ProtectHome = true;
            ProtectKernelTunables = true;
            ProtectKernelModules = true;
            ProtectControlGroups = true;
            RestrictAddressFamilies = [ "AF_UNIX" "AF_INET" "AF_INET6" ];
            UMask = "0077";
          } // lib.optionalAttrs (cfg.receiptSecretFile != null) {
            LoadCredential = [ "nix-receipt:${cfg.receiptSecretFile}" ];
          };
        };
      }

      # O daemon nosd (quando presente) recebe os mesmos kill switches por env.
      (lib.mkIf (config.services ? nosd) {
        nosd.serviceConfig.Environment = lib.mkAfter (
          [
            "NOSD_AI_MANAGED_PATH=${cfg.managedFile}"
            "NOSD_DATA_DIR=${cfg.stateDir}"
          ]
          ++ lib.optional cfg.armRing "NOSD_NIX_RING=1"
          ++ lib.optional cfg.twoPhase "NOSD_NIX_TWO_PHASE=1"
          ++ lib.optional requireReceiptMac "NOSD_NIX_REQUIRE_RECEIPT_MAC=1"
        );
      })
    ];

    environment.systemPackages = [
      (pkgs.writeShellScriptBin "nosd-nix-rollback-request" ''
        set -euo pipefail
        touch ${cfg.stateDir}/nix-rollback.request
        echo "rollback request bruto -> helper exige rollback_mac quando o anel está armado"
        echo "em produção use: nix-approve/reject do gate (NixRingGate.request_rollback)"
      '')
    ];
  };
}
