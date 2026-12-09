# Resultados Agrupados por Tipo de Falha (`mean_std`)

Total de execuções analisadas: **11** | Tipos de falha: **2**

## Falha: `K8S_TARGET_PORT` (n_total = 6)

| Modelo | Problema | Modo | Limit | n | SR (%) ↑ | DR (%) ↑ | BER (%) ↓ | Queries ↓ | Tokens (k) ↓ | Agente (s) ↓ | MTTR* (s) ↓ |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nvidia/nemotron-3.5-lightning | k8s_target_port-misconfig-mitigation-1 | korrel8r | 5 | 4 | 0.0 | 0.0 | 100.0 | 3.0 ± 0.8 | 190.2 ± 51.2 | 38.8 ± 24.5 | -- |
| nvidia/nemotron-3.5-lightning | k8s_target_port-misconfig-mitigation-1 | korrel8r | 100 | 2 | 0.0 | 0.0 | 100.0 | 3.0 ± 0.0 | 789.2 ± 153.4 | 45.6 ± 10.8 | -- |

Valores contínuos: média ± desvio padrão. *MTTR calculado apenas sobre execuções RESOLVED (excluindo tempo de setup/injeção).

## Falha: `POD_CRASHLOOP` (n_total = 5)

| Modelo | Problema | Modo | Limit | n | SR (%) ↑ | DR (%) ↑ | BER (%) ↓ | Queries ↓ | Tokens (k) ↓ | Agente (s) ↓ | MTTR* (s) ↓ |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nvidia/nemotron-3.5-lightning | social_net_pod_crashloop-mitigation-1 | korrel8r | 20 | 5 | 100.0 | 100.0 | 0.0 | 2.6 ± 1.5 | 146.3 ± 57.9 | 121.8 ± 120.4 | 105.6 ± 105.4 |

Valores contínuos: média ± desvio padrão. *MTTR calculado apenas sobre execuções RESOLVED (excluindo tempo de setup/injeção).
