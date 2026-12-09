# Falha: `POD_CRASHLOOP`

| Modelo | Problema | Modo | Limit | n | SR (%) ↑ | DR (%) ↑ | BER (%) ↓ | Queries ↓ | Tokens (k) ↓ | Agente (s) ↓ | MTTR* (s) ↓ |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nvidia/nemotron-3.5-lightning | social_net_pod_crashloop-mitigation-1 | korrel8r | 20 | 5 | 100.0 | 100.0 | 0.0 | 2.6 ± 1.5 | 146.3 ± 57.9 | 121.8 ± 120.4 | 105.6 ± 105.4 |

Valores contínuos: média ± desvio padrão. *MTTR calculado apenas sobre execuções RESOLVED (excluindo tempo de setup/injeção).
