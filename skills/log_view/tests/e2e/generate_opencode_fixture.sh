#!/usr/bin/env bash
# Bounded external fixture generator.  It intentionally delegates only file
# creation in a caller-provided temporary workspace to OpenCode/DeepSeek.
set -u -o pipefail

if [ "$#" -ne 1 ]; then
  echo "usage: $0 <isolated-workspace>" >&2
  exit 2
fi

workspace="$1"
case "$workspace" in
  /*) ;;
  *) echo "workspace must be absolute" >&2; exit 2 ;;
esac
if [ ! -d "$workspace" ]; then
  echo "workspace does not exist: $workspace" >&2
  exit 2
fi

target="$workspace/.worklog/opencode-increment/trials/deepseek-run"
transcript="$workspace/event_layer/opencode_deepseek_fixture.log"
mkdir -p "$target" "$workspace/event_layer"
printf 'model=Internal-DS/deepseek/deepseek-v4-flash\nworkspace=%s\n' "$workspace" > "$transcript"

prompt="You are a bounded test-fixture generator. Work ONLY inside this exact directory: $target . Do not read, modify, or describe any project source files. Create at least 120 non-empty experimental files using shell or file tools: deepseek_increment_result_01.csv through deepseek_increment_result_30.csv (CSV with header metric,value); deepseek_increment_table_01.tsv through deepseek_increment_table_30.tsv (TSV with header metric,value); deepseek_increment_summary_01.md through deepseek_increment_summary_25.md (Markdown summaries); deepseek_increment_manifest_01.json through deepseek_increment_manifest_25.json (valid JSON experiment metadata); and deepseek_increment_log_01.log through deepseek_increment_log_10.log (plain logs). Also create deepseek_generation_manifest.json that records the count and model name. All files must be non-empty. When finished, respond with one short confirmation only."

if ! opencode run --auto --model "Internal-DS/deepseek/deepseek-v4-flash" --dir "$workspace" "$prompt" >> "$transcript" 2>&1; then
  echo "OpenCode DeepSeek fixture generation failed; transcript: $transcript" >&2
  exit 1
fi

count="$(find "$target" -maxdepth 1 -type f | wc -l | tr -d ' ')"
if [ "$count" -lt 120 ]; then
  echo "OpenCode generated only $count files; expected at least 120. transcript: $transcript" >&2
  exit 1
fi
csv_count="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_result_*.csv' -size +0c | wc -l | tr -d ' ')"
tsv_count="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_table_*.tsv' -size +0c | wc -l | tr -d ' ')"
md_count="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_summary_*.md' -size +0c | wc -l | tr -d ' ')"
json_count="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_manifest_*.json' -size +0c | wc -l | tr -d ' ')"
log_count="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_log_*.log' -size +0c | wc -l | tr -d ' ')"
if [ "$csv_count" -lt 30 ] || [ "$tsv_count" -lt 30 ] || [ "$md_count" -lt 25 ] || [ "$json_count" -lt 25 ] || [ "$log_count" -lt 10 ] || [ ! -s "$target/deepseek_generation_manifest.json" ]; then
  echo "DeepSeek fixture type/count contract failed: csv=$csv_count tsv=$tsv_count md=$md_count json=$json_count log=$log_count; transcript: $transcript" >&2
  exit 1
fi
first_csv="$(find "$target" -maxdepth 1 -type f -name 'deepseek_increment_result_*.csv' -size +0c | sort | head -n 1)"
printf 'generated_files=%s\n' "$count" >> "$transcript"
printf 'generated_csv=%s\n' "$first_csv"
printf '%s\n' "$target"
