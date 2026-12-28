# Following an improvement into later tasks

## English

Run `python3 engine/session_learning.py --reviews --json` to see the version used. An empty `skill_version` means the source could not be identified safely. Existing journals stay intact. An old review never inherits today's version.

Run `python3 engine/session_learning.py --effectiveness --json` for the full comparison. Each row identifies the installed proposal and its before and after versions. The two entries in `tasks` count observed tasks on each side of the installation. The two entries per agent in `reviews` show the latest assessment per task on each side. Numbers of suggestions are descriptive. They do not measure defect rates.

For an objective check, `before` and `after` each give the number of failures followed by the number of comparable tasks. For example, `[1, 4]` means one failure in four tasks. The comparison uses the available history between adjacent changes. The weekly report updates this comparison each week. It does not attribute a change in the overall workload to a skill.

| Status | Meaning |
|---|---|
| `no_evidence` | No verifiable baseline failure with matching versions. |
| `observing` | Baseline failure verified. Fewer than three comparable later tasks and no recurrence yet. |
| `improved` | At least three comparable later tasks, all passing the check. |
| `partial` | The failure recurred at a lower rate. |
| `recurring` | The failure recurred at the same or a higher rate. |

Only an observed individual script run can supply a behavioral check. A complete JSON object can be checked against a single explicit list such as `Required JSON fields: order, date`. A list with repeated identifiers can exercise a documented uniqueness requirement when the program prints the list and count. The source must show which column is counted. The report stores counts and fingerprints, excluding raw outputs. One failure counts even if a retry succeeds in the same task. An installation that changes another program cannot claim the improvement.

The three-task convention is a descriptive signal, not a statistical guarantee. A verified recurrence can prompt a follow-up on the first later task, subject to ordinary duplicate handling and human approval. Monitoring never pauses other suggestions, changes a vote, or rolls back a skill. Use separate data directories for rehearsals. Records without a trusted version remain unassigned.

## Português

Consulte `python3 engine/session_learning.py --reviews --json` para ver a versão usada. O campo `skill_version` vazio indica que não foi possível identificar a fonte com segurança. Os registros antigos ficam intactos e não recebem a versão de hoje.

Use `python3 engine/session_learning.py --effectiveness --json` para consultar todas as melhorias. Cada linha identifica a proposta instalada e as duas versões. O campo `tasks` mostra o número de tarefas antes e depois da instalação. As duas entradas por agente em `reviews` mostram a última avaliação por tarefa nos dois períodos. A quantidade de propostas descreve a atividade do agente. Ela não mede a taxa de defeitos.

Nas verificações objetivas, `before` e `after` informam primeiro as falhas e depois o total de tarefas comparáveis. Por exemplo, `[1, 4]` significa uma falha em quatro tarefas. O relatório semanal atualiza a comparação com o histórico disponível entre alterações consecutivas. Mudanças na carga geral de trabalho não são atribuídas à skill.

| Resultado | Significado |
|---|---|
| `no_evidence` | Falta prova de falha anterior nas versões comparadas. |
| `observing` | Há falha anterior, menos de três tarefas posteriores comparáveis e nenhuma reincidência até aqui. |
| `improved` | Pelo menos três tarefas posteriores comparáveis passaram na verificação. |
| `partial` | A falha voltou a ocorrer com frequência menor. |
| `recurring` | A falha voltou com frequência igual ou maior. |

A prova de comportamento depende do resultado individual do programa. O motor compara um objeto JSON completo com uma lista explícita como `Campos JSON obrigatórios: pedido, data`. Uma lista com códigos repetidos permite conferir uma regra documentada de unicidade quando o programa imprime a lista e o total e o código identifica a coluna contada. A medição conserva contagens e identificadores da versão e da regra. Descarta os valores da saída. Se o programa falhar e acertar na segunda tentativa da mesma tarefa, a falha continua contando. Uma mudança em outro programa não recebe o crédito.

Três tarefas são uma convenção para indicar melhora observada. A amostra não garante eficácia estatística. Na primeira reincidência comprovada, o motor já pode propor uma melhoria complementar. Valem os cuidados habituais contra duplicidade e a decisão humana. O acompanhamento não suspende outras sugestões, altera votos ou desfaz melhorias. Use uma pasta de dados separada nos ensaios. Registros sem versão confiável permanecem sem atribuição.
