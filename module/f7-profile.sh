#!/usr/bin/env bash
# Fase 7 — jarbas-f7-profile: deteta GPU/CPU no primeiro boot do live USB e
# aplica o perfil OLLAMA via nixos-rebuild.
#
# Chamado por jarbas-f7-profile.service (oneshot, no first boot da USB).
# Sem sudo/root: rodamos como root (User=root na unit).
# Elo fraco (RISCO): a FATO se que jogo GPU ele abre a tab é com = null.
# W1-01: pipefail e status real do nixos-rebuild (antes: `| tail` engolia falha).
# W2-11: marker só é gravado após sucesso do perfil; gate numérico tok/s
#        (PLANO §3.2) aceita GPU só acima do limiar, senão degrada para cpu.
set -euo pipefail

# Persistência (USB/disco): o marker e o perfil vivem no volume persistente
# quando ele existe; sem ele o comportamento continua efêmero (modo degradado).
persist="${JARBAS_PERSIST_ROOT:-/persist}"
state_dir="${persist}/jarbas"
if [[ -d "$state_dir" && -w "$persist" ]]; then
  marker_dir="$state_dir/markers"
  mkdir -p "$marker_dir"
else
  marker_dir="/var/lib"
fi
marker="$marker_dir/f7-profile.done"
profile_file="/var/lib/jarbas/f7-ollama-profile"
profile_marker="$marker_dir/nixos.profile.applied"
profile_record="${state_dir}/nixos/profile"
rebuild_status_file="${state_dir}/nixos/rebuild-status"

# Gate configurável (sem caminhos hardcoded): variáveis de ambiente lidas da
# unit systemd (module/live-usb.nix) ou exportadas no primeiro boot.
threshold="${F7_TOKS_THRESHOLD:-65.7}"   # baseline CPU medido no WSL (PLANO §15)
ollama_host="${F7_OLLAMA_HOST:-http://127.0.0.1:11434}"
model="${F7_TOKS_MODEL:-}"
timeout_s="${F7_TOKS_TIMEOUT:-180}"

if [[ -f "$marker" && -f "$profile_file" ]]; then
  echo "[f7] perfil já aplicado (marker persistido); pulando detecção"
  exit 0
fi

# Retomada em HW idêntico: o firstboot já decidiu e o perfil está gravado.
if [[ -f "$profile_record" && -f "$profile_marker" ]]; then
  decision="$(python3 - "$state_dir/state.json" <<'PY' 2>/dev/null || true
import json, sys
try:
    print(json.load(open(sys.argv[1], encoding="utf-8")).get("last_decision", ""))
except Exception:
    print("")
PY
)"
  if [[ "$decision" == "RESUME_SAME_HW" ]]; then
    echo "[f7] RESUME_SAME_HW: reaproveitando perfil $(cat "$profile_record")"
    cp -f "$profile_record" "$profile_file" 2>/dev/null || true
    exit 0
  fi
fi

# Mede tokens/s com um prompt CURTO via /api/generate do ollama.
# Imprime apenas o número no stdout; falha => status != 0 (capturado abaixo).
measure_toks() {
  python3 - "$ollama_host" "$model" "$timeout_s" <<'PY'
import json
import sys
import time
import urllib.request

host = sys.argv[1].rstrip("/")
wanted = sys.argv[2]
timeout = float(sys.argv[3])
base = "http://127.0.0.1:11434" if not host else host

try:
    tags = None
    for _ in range(10):
        try:
            with urllib.request.urlopen(base + "/api/tags", timeout=5) as response:
                tags = json.load(response)
            break
        except Exception:
            time.sleep(2)
    if tags is None:
        raise RuntimeError("ollama /api/tags indisponível")

    name = wanted
    if not name:
        models = tags.get("models") or []
        if not models:
            raise RuntimeError("nenhum modelo instalado no ollama")
        name = models[0]["name"]

    payload = json.dumps({
        "model": name,
        "prompt": "Explique em uma frase o que é um hipocampo.",
        "stream": False,
        "options": {"num_predict": 48, "temperature": 0},
    }).encode()
    request = urllib.request.Request(
        base + "/api/generate", data=payload,
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.load(response)
    wall = time.perf_counter() - started
    count = int(result.get("eval_count", 0))
    duration = result.get("eval_duration") or result.get("total_duration") or 0
    toks = (count / (duration / 1e9)) if duration else 0.0
    sys.stderr.write(f"[f7] tok/s: modelo={name} wall={wall:.2f}s eval={count}\n")
    if count <= 0 or toks <= 0:
        raise RuntimeError("medição de tok/s vazia")
    print(f"{toks:.2f}")
except Exception as exc:
    sys.stderr.write(f"[f7] tok/s: medição falhou ({exc})\n")
    sys.exit(2)
PY
}

# Reverte para o perfil CPU: grava o estado e pede um rebuild com o override
# explícito consumido por module/live-usb.nix (JARBAS_OLLAMA_PROFILE=cpu).
# Falha do rollback não aborta o boot: o ISO já vem em cpu, então o estado
# correto é justamente "cpu" — só registramos o motivo no rebuild-status.
degrade_to_cpu() {
  echo "[f7] degradando para cpu (ollama-cpu) — gate tok/s reprovado" >&2
  rebuild_status="cpu-fallback"
  mkdir -p "$(dirname "$profile_file")"
  printf '%s\n' cpu > "$profile_file"
  if JARBAS_OLLAMA_PROFILE=cpu nixos-rebuild switch; then
    echo "[f7] rollback CPU aplicado via nixos-rebuild"
  else
    echo "[f7] rollback CPU FALHOU — perfil marcado cpu (default do ISO); retry no próximo boot" >&2
  fi
}

echo "[f7] detectando hardware..."
detected=""
if command -v nvidia-smi >/dev/null 2>&1; then
  detected="cuda"
elif command -v rocm-smi >/dev/null 2>&1; then
  detected="rocm"
else
  detected="cpu"
fi
echo "[f7] detectado: $detected"

rebuild_status="skipped"
case "$detected" in
  cuda|rocm)
    echo "[f7] aplicando perfil GPU via nixos-rebuild"
    # O override é lido por module/live-usb.nix na avaliação do rebuild.
    if JARBAS_OLLAMA_PROFILE="$detected" nixos-rebuild switch; then
      rebuild_status="ok"
    else
      # Raiz squashfs do live (ou store volátil): o switch não é possível.
      # Não aborta o boot — o ISO já sobe em ollama-cpu; o organismo continua
      # utilizável e o motivo fica registrado em nixos/rebuild-status.
      echo "[f7] nixos-rebuild FALHOU (raiz imutável?) — seguindo em cpu" >&2
      rebuild_status="failed"
      detected="cpu"
    fi

    if [[ "$rebuild_status" == ok ]]; then
      # W2-11: gate numérico — aceita GPU somente acima do limiar.
      toks=""
      if ! toks="$(measure_toks)"; then
        degrade_to_cpu
        detected="cpu"
      elif awk -v t="$toks" -v th="$threshold" 'BEGIN { exit !(t > th) }'; then
        echo "[f7] gate tok/s OK: $toks > $threshold — perfil $detected aceito"
      else
        echo "[f7] gate tok/s REPROVADO: $toks <= $threshold" >&2
        degrade_to_cpu
        detected="cpu"
      fi
    fi
    ;;
  cpu)
    echo "[f7] CPU-only profile: ollama-cpu (default do NixOS 26.05)"
    ;;
esac

if [ -d "$(dirname "$profile_file")" ]; then
  printf '%s\n' "$detected" > "$profile_file"
fi

# model-fit runtime: llmfit perfila o HW e escolhe o melhor modelo
# (catálogo + score + tps estimado); registra no nsgdb; --apply puxa.
if [ -x /etc/jarbas/jarbas-model-fit ]; then
  echo "[f7] model-fit (llmfit)..."
  if ! /etc/jarbas/jarbas-model-fit --apply; then
    echo "[f7] model-fit indisponível (degradado: segue)" >&2
  fi
else
  echo "[f7] model-fit wrapper ausente — pulado (degradado: qwen3:0.6b default)" >&2
fi

mkdir -p "$(dirname "$profile_record")" 2>/dev/null || true
printf '%s\n' "$detected" > "$profile_record" 2>/dev/null || true
printf '%s\n' "$rebuild_status" > "$rebuild_status_file" 2>/dev/null || true
touch "$profile_marker" 2>/dev/null || true
touch "$marker"
echo "[f7] perfil do organismo marcado: $detected"
