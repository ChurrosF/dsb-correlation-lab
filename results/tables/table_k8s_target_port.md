# Falha: `K8S_TARGET_PORT`

| Modelo | Problema | Modo | Limit | n | SR (%) ↑ | DR (%) ↑ | BER (%) ↓ | Queries ↓ | Tokens (k) ↓ | Agente (s) ↓ | MTTR* (s) ↓ |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nvidia/nemotron-3.5-lightning | k8s_target_port-misconfig-mitigation-1 | korrel8r | 5 | 4 | 0.0 | 0.0 | 100.0 | 3.0 ± 0.8 | 190.2 ± 51.2 | 38.8 ± 24.5 | -- |
| nvidia/nemotron-3.5-lightning | k8s_target_port-misconfig-mitigation-1 | korrel8r | 100 | 2 | 0.0 | 0.0 | 100.0 | 3.0 ± 0.0 | 789.2 ± 153.4 | 45.6 ± 10.8 | -- |

Valores contínuos: média ± desvio padrão. *MTTR calculado apenas sobre execuções RESOLVED (excluindo tempo de setup/injeção).
