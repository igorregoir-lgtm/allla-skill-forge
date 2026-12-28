<p align="center">
  <img src="assets/allla-skill-forge-light.png" alt="allla Skill-Forge" width="220" />
</p>

<h1 align="center">allla Skill-Forge</h1>

<p align="center">
  <strong>Seu agente avalia as skills e propõe melhorias automaticamente.</strong><br />
  Aprove a mudança preparada uma única vez. O Skill-Forge 3.0.0 aplica a melhoria, testa e acompanha se o problema volta nas próximas tarefas.<br />
  Funciona com <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>Codex</strong>, <strong>Cursor</strong>, <strong>Grok Build</strong> e <strong>Hermes</strong>.
</p>

<p align="center">
  <a href="https://github.com/igorregoir-lgtm/allla-skill-forge/actions/workflows/ci.yml"><img src="https://github.com/igorregoir-lgtm/allla-skill-forge/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>Português (Brasil)</strong>
</p>

---

## O que este kit resolve

**Seu agente procura maneiras de melhorar o próprio trabalho, mesmo quando tudo dá certo.**

[Ative a avaliação automática](#instalação-rápida) do **allla Skill-Forge** uma vez no projeto. A partir daí, o agente revisa por conta própria as *skills* que usa em cada tarefa. São as instruções que orientam o trabalho dele. Quando encontra uma forma de melhorar o resultado, **ele propõe a mudança sem que você precise pedir**.

**A resposta veio certa. A skill também acertou?** Às vezes o agente precisa refazer uma conta para entregar o resultado correto. Com a [integração ativa](docs/review-coverage.md), o Skill-Forge também confere o que aconteceu no caminho. Você pode receber uma sugestão mesmo sem apontar um erro, pedir uma avaliação ou usar `/skill-end`.

Imagine que todos os testes da sua loja virtual passaram. Ao revisar a skill que usou, o agente percebe que uma situação ficou de fora. E se a conexão cair e a loja receber o mesmo pedido duas vezes?

> **Sugestão do agente**
>
> **O que mudar?** Incluir um teste que envie duas vezes o mesmo pedido e confira se o estoque diminui uma única vez.
>
> **Como isso ajuda a loja?** Se há 10 camisetas e o cliente compra uma, devem sobrar 9. Se o estoque cair para 8, o teste avisa que o sistema contou a mesma venda duas vezes.
>
> **Recomendo aprovar.** O teste usa o número do pedido para distinguir um reenvio de uma nova compra.

E se a ideia fosse bloquear pedidos com itens iguais? A recomendação seria **rejeitar**. Um cliente pode comprar a mesma camiseta em dois pedidos diferentes.

**Você aprova uma vez e o Skill-Forge cuida do resto.** Quando a proposta já traz a alteração pronta, basta aprová-la na janela de revisão. Pode fechar a conversa. O kit testa a mudança, instala a melhoria, atualiza as ferramentas conectadas e registra o resultado no seu computador.

**Resolveu o problema?** Imagine que uma skill conte o mesmo pedido duas vezes. Com um [exemplo que possa repetir](docs/automatic-application.md#check-one-proposal), o kit confere a versão anterior, a mudança proposta e a versão instalada. Você pode ver no comprovante se o erro apareceu antes e desapareceu depois. Se só foi possível conferir a redação de uma instrução, o comprovante deixa isso claro.

**Falta um teste funcional?** Se a proposta de teste oferecer o uso do [Codex CLI](#dados-e-provedores), sua aprovação também autoriza a criação do teste que falta. O kit confirma que ele detecta erros, faz o cadastro e volta a executá-lo nas próximas atualizações.

Se você rejeitar a proposta, a skill fica como estava.

### Dá para confiar na melhoria sugerida?

**Veja o que o agente encontrou.** A lista tem seis inscrições e só quatro códigos diferentes. Se a regra diz que cada código ocupa uma vaga, a skill precisa contar quatro. Quando a proposta está ligada à mesma tarefa, o parecer local pode comparar o relato com a [execução registrada](docs/review-coverage.md). Se o agente escrever que havia três códigos distintos, o parecer aponta a diferença e explica o que conferir antes de decidir.

**A proposta muda o programa que fez a conta?** Imagine que o agente prometa corrigir a contagem, mas só acrescente um exemplo de código ao arquivo de instruções `SKILL.md`. O programa continua igual. Antes de você decidir, o [parecer](docs/proposal-review.md) pode recomendar **rejeitar por enquanto** e explicar o que falta. O mesmo vale se a proposta alterar outro programa e deixar intacto o que contou as vagas.

**Como saber se funcionou?** Quando identifica o programa usado na tarefa, o Skill-Forge confere se a proposta o modifica, sem executar o código proposto. Alterar o arquivo certo é o primeiro passo. Depois da aprovação, um [teste de aceitação](docs/automatic-application.md#check-one-proposal) com as mesmas seis inscrições pode confirmar se o programa passou a contar quatro vagas ocupadas.

**Você continua no controle.** O parecer reconhece relatos em português e inglês, inclusive quando falta um campo obrigatório, como a unidade em uma remessa de 26 caixas. Ele avisa se um teste falhou ou se faltam evidências. O agente continua livre para sugerir melhorias preventivas. Se a proposta ainda é só uma ideia, você vê que falta preparar a alteração.

**Confira se a proposta chegou.** Se o Grok Build informar que bloqueou a gravação, o relatório `--reviews` mostra que a avaliação ficou inconclusiva. O kit respeita o bloqueio. No Hermes, o agente recebe os caminhos dos arquivos de apoio que o kit conseguiu localizar. Quando o kit consegue separar a saída de um comando dos demais, mas ainda falta confirmar se ele deu certo, pede uma conferência separada.

### O que mudou no Skill-Forge 3.0.0?

**A correção continuou funcionando?** Uma skill de expedição esquecia a data obrigatória da remessa. Você aprovou a melhoria e o teste passou. Agora o relatório semanal pode mostrar quantas vezes a data faltou antes e depois da mudança, comparando tarefas semelhantes e a versão da skill usada em cada uma.

Se o erro voltar, o agente já pode sugerir um novo ajuste. Você continua decidindo. As primeiras verificações cobrem campos obrigatórios em JSON e contagens de itens distintos. Quando faltam dados para comparar, o relatório deixa isso claro. [Veja como interpretar o resultado](docs/observed-effects.md#português).

### No Skill-Forge 2.19.0

**Volte direto ao que estava fazendo.** Imagine que você viu uma sugestão para melhorar um teste de importação e reabriu a conversa uma hora depois. O Skill-Forge consulta o histórico de entrega para evitar repetir a sugestão. Se o conteúdo mudar, a nova versão pode aparecer na hora.

**Um aviso basta.** O Grok Build pode reconhecer o aviso que já apareceu naquela conversa. O Claude Code recebe a orientação de só mencionar o lembrete na resposta se você perguntar. Ao escolher **Adiar**, você ganha quatro horas sem avisos daquela versão no Grok Build, no Claude Code, no Hermes e no Antigravity que compartilham a mesma fila.

**O aprendizado continua mesmo quando a pasta só permite leitura.** No macOS, Windows e Linux, o kit tenta guardar o recibo de entrega numa pasta temporária privada quando não consegue gravá-lo no local habitual. Se os dois locais estiverem indisponíveis, o aviso ainda pode chegar pelo próprio agente. Ele continua avaliando as skills e propondo melhorias. [Veja como o kit confere a entrega](docs/review-coverage.md#opening-reminders).

### No Skill-Forge 2.18.0

**Veja o que aguarda sua decisão mesmo quando o agente responde com uma palavra.** O Hermes e o Antigravity podem mostrar o lembrete direto no terminal. Se registrar uma falha no envio, o Skill-Forge confere se a proposta ainda precisa da sua atenção antes de tentar um único aviso na tela do Mac, Windows ou Linux. [Confira por onde o aviso passou](docs/review-coverage.md#opening-reminders).

**Confira se o aviso chegou.** O histórico local mostra por onde o lembrete passou e quando foi possível confirmar sua exibição. Se dois agentes tentarem avisar sobre a mesma proposta ao mesmo tempo, o kit agrupa os avisos de reserva.

### No Skill-Forge 2.17.0

**Retome de onde parou.** Com as [integrações ativas](docs/review-coverage.md), o Grok Build, o Claude Code, o Antigravity e o Hermes no terminal consultam as propostas ao iniciar uma conversa. Escolha **Adiar** e os agentes que compartilham a fila suspendem os avisos sobre aquela versão por quatro horas. As outras propostas continuam chegando.

**Experimente à vontade, sem receber pedidos de aprovação do ensaio.** O Skill-Forge continua avaliando as skills e salvando melhorias durante o [ensaio](#experimente-o-kit-sem-interromper-seu-trabalho). Você pode consultá-las quando quiser. Só a fila do dia a dia envia lembretes automáticos.

### No Skill-Forge 2.16.2

**Faça testes sem interromper seu trabalho.** As propostas em pastas temporárias continuam disponíveis para revisão manual. Elas deixam de abrir o cartão flutuante no Mac e de pedir uma segunda opinião no macOS, no Windows e no Linux. Para [fazer um ensaio fora da pasta temporária](#experimente-o-kit-sem-interromper-seu-trabalho), use uma fila separada e defina `SKILLFORGE_REHEARSAL=1`.

### No Skill-Forge 2.16.1

**Veja o que você aprovou e ainda não entrou em vigor.** Abra `--review` mesmo quando não houver propostas para votar. Se uma instalação falhou, você verá o motivo. Depois de corrigir a causa, escolha **Retomar aplicação** para usar a aprovação original da mesma mudança. O agente que já começou uma instalação continua responsável por ela.

O bot opcional de manutenção agora instala o Hono 4.13.28. Um novo teste confere se todas as versões registradas para instalação atendem ao [aviso de segurança](https://github.com/advisories/GHSA-fchq-xxfc-3c5m).

### Na versão 2.16.0

**Decida na mesma janela, qualquer que seja o agente.** A revisão mostra o mesmo texto e as mesmas três escolhas em todo lugar. Ela pede seu nome uma única vez, e o motivo é opcional. O macOS usa a janela do próprio sistema.

**Ouça um modelo que não escreveu a proposta.** Ligue a [segunda opinião](#peça-uma-segunda-opinião-antes-de-decidir) e um modelo de outra empresa tenta derrubar cada proposta. O cartão mostra quem respondeu, a recomendação e a principal objeção. A opção vem desligada porque envia texto a outro provedor.

**Veja as propostas onde você trabalha.** No macOS, um [cartão pequeno](#veja-a-proposta-onde-você-trabalha-no-mac) aparece sobre o Codex, o Antigravity, o Claude Code, o Cursor ou o Grok quando há uma proposta à sua espera. Ele nunca toma o teclado e pode ser desligado.

**Ligue ou desligue cada um com um comando.** `python3 engine/preferences.py` mostra as duas escolhas. Só você vota.

### Quando um serviço fica temporariamente indisponível

**Uma aprovação basta, mesmo se um serviço sair do ar.** Imagine que você aprove uma melhoria e um serviço usado pelo teste pare de responder. Se o teste exceder o tempo limite ou sinalizar uma falha temporária, o Skill-Forge restaura a versão anterior e [volta a tentar em segundo plano](docs/automatic-application.md#automatic-retries). Pode fechar a conversa. Quando o teste passar, o kit conclui a atualização com a sua aprovação original.

**Você continua no controle durante a espera.** O comprovante mostra quando será a próxima tentativa. Enquanto a melhoria estiver na fila, você pode retirar a aprovação. Se o teste identificar um erro de funcionamento, o kit para e registra o que aconteceu.

### Outras formas de acompanhar as melhorias aprovadas

**Aprove uma vez cada melhoria da mesma skill.** Uma proposta altera a conferência de pedidos repetidos e outra ajusta os cancelamentos. O Skill-Forge pode combinar acréscimos e alterações compatíveis em trechos distintos quando consegue comprovar as mudanças intermediárias. Ele volta a conferir as instruções anteriores. Se outra aprovação já atendeu exatamente ao pedido, o comprovante registra o resultado e o arquivo fica intacto. Em caso de conflito, o motor pausa a instalação e preserva sua decisão. [Veja os critérios e limites](docs/automatic-application.md#combining-approvals-for-one-skill).

**Descubra por que um teste reprovou a mudança.** Se um teste cadastrado falhar, o Skill-Forge pode guardar no seu computador uma cópia da alteração proposta e a mensagem do teste. Você pode [consultar a falha](docs/automatic-application.md#local-evidence-of-a-rejection) sem repetir a aplicação. A mensagem fica fora do comprovante comum e do painel da equipe.

### O que mais o kit faz por você

- **Encontra a skill certa.** Descreva a tarefa em português ou inglês. O `skill-match` sugere uma skill mesmo que você não saiba o nome dela.
- **Ajuda a manter as skills em dia.** A `skill-stocktake` mostra o que mudou. O `skills_doctor.py` encontra instruções longas demais, scripts ausentes, atalhos quebrados e comandos indisponíveis.
- **Resume a sessão quando você quiser.** O comando opcional `/skill-end` reúne as propostas em aberto, as correções registradas e os pedidos que ficaram sem uma skill adequada.

**Auditorias periódicas em menos de 1 segundo** [nos testes com 300 skills simuladas](docs/claims.md). A busca de skills e as auditorias funcionam no seu computador, sem internet, e usam apenas a biblioteca padrão do Python 3.9 ou superior.

**Sua semana de skills em um só lugar.** [O relatório local](#seu-relatório-semanal-de-skills) chega no macOS, Windows e Linux. Veja o que mudou e abra as propostas que aguardam sua decisão. Funciona sem Slack, Cursor, chave de API ou modelo de IA.

**Trabalha em equipe?** O robô opcional `steward-bot` faz um inventário semanal das skills e avisa a equipe no Slack quando há novidades ou pendências. Ele informa quantas propostas estão em aberto sem expor o conteúdo delas. Também revisa mudanças nas skills no GitHub e pede aprovação antes de abrir um pull request para reunir skills semelhantes. Até agora ele só foi testado contra um Slack e um GitHub simulados; [ensaie-o](steward-bot/REHEARSAL.md) antes que a equipe dependa dele.

## Instalação Rápida

Escolha uma das três opções. Substitua `/path/to/project` pela pasta do seu projeto. Depois da configuração, abra uma nova sessão nessa pasta para o agente carregar as regras.

**A aplicação automática já vem nas três opções de instalação.** Com as regras do projeto ativas, o agente procura melhorias durante cada tarefa, mesmo quando tudo dá certo. Ele prepara e testa a alteração, explica como ela ajuda e espera sua decisão. Assim que você aprova, o Skill-Forge aplica a mudança. Você não precisa apontar um erro, usar `/skill-end` ou ativar outra configuração.

### Opção A — Plugin Nativo no Antigravity

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
agy plugin install ./allla-skill-forge
```

**Ative a avaliação automática no projeto.** O plugin inclui as quatro skills e as regras de avaliação. Se o agente já carrega essas regras, basta uma cópia. Caso contrário, inclua o conteúdo de [`rules/AGENTS.md`](rules/AGENTS.md) no `AGENTS.md` do projeto ou no arquivo de instruções que o agente carrega. Com as regras ativas, ele avalia as skills durante a tarefa, sem precisar de um comando extra.

Para incluir as regras pelo terminal, use o comando abaixo. Ele também registra onde o kit está instalado.

```bash
./allla-skill-forge/install.sh --rules-only "/path/to/project/AGENTS.md"
```

### Opção B — Plugin Nativo no Claude Code

No Claude Code 2.1.275 ou superior, instale pelo marketplace.

```bash
/plugin install allla-skill-forge --marketplace igorregoir-lgtm/allla-skill-forge
```

Ou carregue uma cópia local do kit a partir da pasta do seu projeto.

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
claude --plugin-dir ./allla-skill-forge
```

**Ative a avaliação automática no projeto.** Nas duas formas de instalação, inclua o conteúdo de [`rules/AGENTS.md`](rules/AGENTS.md) no `CLAUDE.md` que o Claude Code carrega no projeto. Assim, ele avalia as skills durante a tarefa sem um comando extra, inclusive quando lê uma skill diretamente de um arquivo.

Se preferir, execute o comando abaixo na pasta do kit instalado. Se usou o marketplace, localize a pasta do plugin no Claude Code. Se usou uma cópia local, entre em `allla-skill-forge`.

```bash
./install.sh --rules-only "/path/to/project/CLAUDE.md"
```

### Opção C — Instalação Universal Multiagente (Codex, Cursor, Grok Build, Hermes ou Ambiente Misto)

**Ative a avaliação automática no projeto.** Inclua o conteúdo de [`rules/AGENTS.md`](rules/AGENTS.md) no arquivo de instruções que seu agente carrega, como `AGENTS.md` ou `CLAUDE.md`. Com as regras ativas, o agente avalia as skills durante a tarefa, sem precisar de um comando extra. A opção `--project-rules` faz essa inclusão por você.

**Para a segunda avaliação automática**, siga o [guia de integração](docs/review-coverage.md). No Grok Build, acrescente os eventos de [hooks.json](integrations/grok/hooks.json) ao arquivo `~/.claude/settings.json`, preservando as outras configurações e evitando duplicatas. Quem já usa o Grok Build deve incluir também `PermissionDenied` e `PostToolUseFailure` e reiniciar o cliente. No Windows, use o Git Bash com Python no PATH. No Hermes, ative o [plugin](integrations/hermes/skill-forge) no perfil que você usa. O Cursor tem uma integração própria para registrar o uso.

**O agente indicou a skill errada?** Ele pode propor uma [regra de roteamento](docs/automatic-application.md#change-a-routing-rule) com exemplos do que deve mudar e do que precisa continuar igual. Depois da aprovação, o kit repete os pedidos e confere qual skill ficou em primeiro lugar.

**Usa um perfil personalizado do Hermes?** Antes de instalar, defina `HERMES_HOME` com o caminho completo desse perfil. O instalador guarda a pasta em que criou os atalhos de cada agente. Se uma instalação antiga guardou apenas os nomes dos agentes, rode o instalador novamente com o mesmo perfil, acervo e pasta de dados.

```bash
git clone https://github.com/igorregoir-lgtm/allla-skill-forge.git
cd allla-skill-forge
./install.sh --dry-run --project-rules "/path/to/project/AGENTS.md"
./install.sh --project-rules "/path/to/project/AGENTS.md"
```

**Já tem uma pasta de skills?** Acrescente `--store "/path/to/skills"` ao comando de instalação. O kit guarda a pasta escolhida para as próximas sessões. Use uma pasta na qual você possa gravar. Se a ferramenta gerencia os arquivos de uma extensão, mantenha suas próprias skills em uma pasta separada.

Sem `--project-rules`, o instalador cria os atalhos e registra a localização do kit e do acervo. A aprovação de uma edição preparada continua funcionando pelo terminal. Para receber sugestões automáticas na conversa, carregue as regras do projeto. A instalação universal não instala hooks para registrar o uso das skills.

Se houver conflito com uma skill local, o instalador preserva a cópia existente, conclui os demais passos e retorna o código `2`. Se mover o kit, rode o instalador novamente. No Windows, use o Git Bash com o Modo de Desenvolvedor ativo ou como administrador para permitir atalhos simbólicos.

### Como conferir ou remover a avaliação automática

Nas três opções, use `--rules-only` para configurar outro projeto sem mexer nos atalhos. O instalador preserva as demais instruções, evita duplicatas e registra o caminho do kit na pasta de dados, por padrão em `~/.skillforge/root`. Se copiar as regras manualmente, confira se o agente encontra a pasta do kit por esse arquivo ou pela variável `SKILLFORGE_ROOT`, `PLUGIN_ROOT` ou `CLAUDE_PLUGIN_ROOT`.

**Já usa o kit?** Repita o comando `--rules-only` para atualizar as regras que o instalador incluiu. Se você colou uma versão antiga ou editou o trecho, compare-o com [as regras atuais](rules/AGENTS.md) e preserve suas adaptações. Em um projeto com vários agentes, inclua as regras uma vez em cada arquivo de instruções que eles usam.

**O agente precisa carregar as regras e ter permissão para salvar propostas.** Se a gravação falhar, as regras orientam o agente a apresentar a ideia na conversa e avisar que ela ficou sem registro. Com apenas as regras, o registro depende do agente. As integrações permitem que o motor acompanhe o uso diretamente.

Na pasta do kit, consulte as propostas salvas com `python3 engine/session_learning.py --pending`. Use a mesma pasta de dados do agente.

#### Aprove o teste uma vez e acompanhe o resultado de cada mudança

Imagine que sua oficina reserve uma vaga quando uma encomenda é confirmada e a libere quando a encomenda é cancelada. **Se alguém inverter essas ações na próxima atualização, o teste deve perceber.**

1. **O kit identifica a oportunidade.** Após três tarefas diferentes na mesma instalação, ele verifica se a skill tem um teste funcional. Se faltar, propõe um caso e explica por que vale a pena. Você não precisa apontar um erro nem usar o `/skill-end`.
2. **Você decide.** O kit consegue preparar o teste a partir de uma tabela de decisão como a da oficina. Para regras em texto livre ou em um programa Python da skill, o agente pode preparar um teste com dados fictícios. Se a proposta oferecer o uso do Codex e ainda não tiver um teste anexado, sua aprovação inicia a [criação automática do teste](docs/automatic-application.md#when-the-agent-could-not-prepare-the-test). Isso vale também quando o kit recusou o rascunho do agente durante o preparo.
3. **O kit testa o próprio teste.** Após o aceite, ele verifica o caso na versão instalada e em duas cópias com defeito. Na oficina, uma fica sem regras e a outra troca as ações de reservar e liberar. O teste precisa acertar o caso original e detectar os dois erros.
4. **O kit cadastra e confere.** Ele guarda o teste fora da skill, executa a cópia cadastrada e [registra o resultado](#o-que-acontece-quando-você-aprova). A criação do teste preserva a skill. Se uma atualização futura falhar no teste, o kit tenta restaurar a versão anterior e indica o motivo.

**No macOS, Windows e Linux**, o teste de tabela usa apenas Python 3.9 ou superior. Para que o Codex escreva o teste que falta, instale o Codex CLI e entre na sua conta. Para executar qualquer teste escrito por um agente, prepare o [Docker local com a imagem necessária](docs/automatic-application.md#automatic-functional-tests). Se uma etapa falhar, sua aprovação continua salva. O comprovante mostra o que foi executado e o que falta resolver. Uma skill pode continuar evoluindo mesmo sem teste cadastrado.

**Quer priorizar skills sensíveis?** Defina `SKILLFORGE_HIGH_IMPACT=deploy,invoice-import` no ambiente do agente para receber a proposta no primeiro uso confirmado. O motor conta chamadas e usos declarados. A leitura de uma skill só conta depois da avaliação da tarefa. Há uma vaga para sugestões automáticas de teste. Se estiver ocupada, o motor volta a verificar a outra skill no próximo uso ou avaliação. Ele respeita a decisão anterior para cada skill e mantém a fila de melhorias disponível.

#### Decida em sequência, sem esperar pela aplicação

**Tem três propostas à sua espera? Aprove a primeira, rejeite a segunda e deixe a terceira para depois.** Cada decisão fica salva antes de você passar à próxima. Pode fechar a janela e voltar ao seu trabalho enquanto o Skill-Forge verifica e instala as mudanças aprovadas.

Na pasta do kit, em **macOS, Windows ou Linux**, execute

```bash
python3 engine/session_learning.py --review
```

No Windows, substitua `python3` por `py -3`. Para ver os botões em português, acrescente `--language pt-BR`. A revisão é a mesma, qualquer que seja o agente que fez a proposta. Escolha **Aprovar e aplicar**, **Rejeitar** ou **Adiar**. Ela pede seu nome na primeira vez e o guarda neste computador. Para que peça de novo, rode `engine/preferences.py` com `reviewer off`. O motivo é opcional. Em branco, o histórico registra que ninguém escreveu um. Para decidir pelo terminal, acrescente `--terminal`. O macOS mostra a janela do próprio sistema, uma proposta por vez. No Windows e no Linux, a janela usa a interface gráfica opcional Tk do Python, e fechá-la deixa pendentes a proposta atual e as seguintes. Sem janela, a revisão passa para o terminal interativo.

Consulte `--pending` para saber o que falta decidir ou aplicar. Se uma verificação falhar, seu aceite fica registrado e a próxima melhoria segue normalmente. Use `--resume` para retomar uma fila interrompida. Veja [como acompanhar a aplicação](docs/automatic-application.md#review-in-sequence).

**No macOS, Windows e Linux**, basta ter Python para testar tabelas de decisão, a ordem das instruções e a indicação de skills. Testes em Python escritos por um agente usam o [Docker local](docs/automatic-application.md#an-agent-written-case-for-prose-or-a-python-module).

Para aprovar uma proposta por outro aplicativo, acrescente `--background` ao comando de aceite `--decide`. O kit salva a decisão e inicia o trabalho a partir da própria pasta. Você pode fechar a conversa e acompanhar o resultado com `--receipt SLUG --json`.

**Abriu a janela de aprovação em outro perfil?** Mantenha o mesmo acervo, o histórico e a pasta de dados (`SKILLFORGE_DATA` ou `PLUGIN_DATA`). Mesmo que `HOME`, `USERPROFILE` ou `HERMES_HOME` aponte para outro lugar, o Skill-Forge reencontra a pasta original do Hermes e a confere antes de criar o teste e ao sincronizar. Tudo acontece automaticamente, sem alterar suas configurações nem pedir outra aprovação.

#### Confira cada avaliação, mesmo sem proposta

Na pasta do kit, execute `python3 engine/session_learning.py --reviews --language pt-BR`. Cada linha mostra a skill, a tarefa e a hora. Se o agente a avaliou, você vê a justificativa e a proposta, quando houver. Se faltou a avaliação, aparece **sem avaliação registrada**. Sem registro de uso, o kit avisa que faltam dados.

O relatório semanal destaca as skills com avaliações em aberto. Para ver só uma tarefa, acrescente `--task ID` à consulta. A contagem inclui os usos observados ou declarados pelo agente. Uma avaliação registrada permite conferir a conclusão do agente e discordar dela.

**Como funciona a segunda avaliação no Grok Build, no Hermes, no Claude Code e no Antigravity?** Com as [integrações ativas](docs/review-coverage.md), o motor acompanha a tarefa em quatro etapas.

1. Registra qual skill o agente abriu ou executou, inclusive quando chamou o programa da skill diretamente.
2. Se o agente concluiu cedo demais que estava tudo certo, reabre a avaliação quando o programa roda.
3. Procura sinais de que o agente precisou corrigir ou completar a resposta, como um total diferente do que o programa calculou.
4. Se faltar uma avaliação ou houver uma contradição, faz uma segunda conferência com os dados disponíveis. Quando consegue demonstrar a divergência, registra a sugestão para você decidir.

**Por exemplo**, cinco fichas podem representar só três inscrições. Se o regulamento exige um código único e o programa conta as cinco fichas, o motor pode sugerir que cada código conte uma vez. Também pode detectar campos obrigatórios ausentes de um resultado em JSON. O agente pode propor outras melhorias livremente.

A conferência local precisa receber os eventos de uso e de conclusão. Se faltar prova, a avaliação fica em aberto. Uma ideia salva pelo motor ainda precisa virar uma mudança testada. Veja [como conferir esses resultados](docs/automatic-review.md).

Para remover somente as regras que o instalador incluiu, use o mesmo caminho da instalação. Para remover somente os atalhos da opção C, use `./install.sh --remove`.

```bash
./install.sh --rules-only "/path/to/project/AGENTS.md" --remove
```

## Seu relatório semanal de skills

**Veja o que merece sua atenção nesta segunda-feira.** O robô reúne problemas técnicos, skills longas que você usa com frequência e propostas de melhoria. Abra o nome de uma skill na fila para ler a proposta local. Só você decide o que aplicar.

**Gere uma prévia.** Na pasta do kit, use Python 3.9 ou superior. O primeiro exemplo usa a pasta configurada, que pode conter apenas as quatro skills incluídas. No segundo, substitua o caminho pela pasta original das suas skills. No Windows, você pode trocar `python3` por `py -3`.

```bash
python3 engine/local_steward.py
python3 engine/local_steward.py --store "/path/to/skills" --language pt-BR
```

**Receba o relatório automaticamente.** Execute uma vez o comando abaixo. Use a mesma pasta e o idioma da prévia que preferiu. O padrão é inglês. Mantenha a pasta do kit no mesmo lugar.

```bash
python3 engine/local_steward.py --install --store "/path/to/skills" --language pt-BR
```

A primeira edição abre após a instalação. Depois, a entrega acontece às **segundas-feiras, às 9h locais**. Se o computador estiver desligado, o robô tenta de novo ao entrar na sessão e a cada hora. Um aviso resume as contagens. Se a entrega falhar, o robô pede uma notificação de falha uma vez por dia. O sistema pode silenciar os avisos.

| Sistema | O que você precisa |
|---|---|
| macOS | Sessão de usuário com `launchd` |
| Windows | Agendador de Tarefas e Windows PowerShell com o módulo ScheduledTasks |
| Linux | Sessão gráfica com `systemd --user`, `xdg-open` e, para avisos, `notify-send`. A agenda usa `XDG_CONFIG_HOME` ou `~/.config` |

Há uma agenda integrada por usuário. Para salvar uma edição por semana com seu próprio agendador, execute `python3 engine/local_steward.py --weekly`. Para remover a agenda integrada e preservar os relatórios, execute separadamente o comando abaixo.

```bash
python3 engine/local_steward.py --remove
```

**Como ler os números.** A primeira edição semanal serve de referência. A próxima mostra quais skills entraram, mudaram ou saíram, inclusive mudanças em arquivos de apoio. O relatório compara os últimos sete dias com os sete anteriores e informa quando faltam registros. A prévia não altera a comparação.

### A melhoria funcionou nas tarefas seguintes?

O Skill-Forge registra a versão da skill no momento do uso. Se ela mudar antes da avaliação, a tarefa continua vinculada à versão usada. O relatório semanal mostra quantas tarefas comparáveis apresentaram a mesma falha antes e depois de uma alteração instalada. Para consultar o histórico de uma skill, use o comando abaixo.

```sh
python3 engine/session_learning.py --effectiveness --skill my-skill --json
```

Imagine que um programa deixe de entregar a data de um pedido. Depois da correção, o motor confere a presença dos campos obrigatórios nas próximas saídas completas. Se a data voltar a faltar, o parecer da proposta complementar identifica a mudança anterior e informa quantas vezes o problema apareceu. Você decide sobre a nova proposta. O acompanhamento funciona durante o trabalho e dispensa o `/skill-end`.

Hoje, o motor consegue conferir campos obrigatórios em JSON e contagens de identificadores únicos quando a execução permite verificar a regra. Compara o mesmo agente, acervo, programa e critério nas duas versões consecutivas. Várias execuções na mesma tarefa contam uma vez. Para outras skills, o histórico separa os usos e as avaliações por versão. Uma avaliação favorável, sozinha, não comprova um ganho.

[Como interpretar os resultados e os limites da medição](docs/observed-effects.md#português)

**Escolha a fonte.** O kit verifica o histórico de decisões do Skill-Forge. Se a pasta escolhida for `.agents/skills` com registros da allla em `.agents/.estado/aprendizado-sessao`, o robô lê os usos e as propostas locais da allla. Valida os campos dos arquivos Markdown e sinaliza dados incompletos. Use `--source kit` ou `--source allla` para fixar a fonte. As filas ficam separadas.

**Verifique os scripts.** Acrescente `--project "/path/to/project"` para conferir referências em uma pasta de projeto. Repita a opção para outros projetos. O robô ignora atalhos internos e não executa scripts das skills. Em uma instalação da allla de sua confiança, `--trust-allla-doctor` autoriza executar o verificador local `.agents/bin/skills-doctor.py` para conferir projetos e atalhos. A escolha da pasta, sozinha, nunca ativa essa execução.

**Já recebia o relatório original da allla no Mac?** Use a pasta original, `--source allla`, `--language pt-BR` e `--legacy-mac` na prévia. Confira os números antes de repetir com `--install`. Essa opção preserva a agenda de Brasília, a comparação e os arquivos em `local-steward/reports`, incluindo `ultimo.html`. O robô guarda uma cópia da agenda reconhecida e não substitui uma agenda desconhecida.

Os relatórios ficam em `$SKILLFORGE_DATA/local-steward/` (por padrão, `~/.skillforge/local-steward/`), separados por acervo e histórico. Abra `preview.html` para a prévia ou `latest.html` para a edição mais recente. Mantenha os relatórios privados. Podem conter nomes, diagnósticos e caminhos locais para as propostas. O robô deixa de fora o texto dos pedidos e das propostas.

## O que está incluído

| Camada | Componente | Finalidade |
|---|---|---|
| Manifestos duplos | `plugin.json` e `hooks.json` | Plugin nativo do Antigravity (`PLUGIN_ROOT` e `PLUGIN_DATA` lidas por `engine/paths.py`) |
| Manifestos duplos | `.claude-plugin/plugin.json`, `hooks.json` e `marketplace.json` | Plugin nativo do Claude Code e instalação direta por marketplace (`${CLAUDE_PLUGIN_ROOT}`) |
| Motor Python 3.9+ | `engine/skill_match.py` | Roteador offline TF-IDF com ponte português-inglês, raiz das palavras e invalidação automática por impressão digital |
| Motor Python 3.9+ | `engine/session_learning.py` | Telemetria JSONL com trava, captura de correções, fila de propostas com aprovação e adaptadores de hooks |
| Motor Python 3.9+ | `engine/functional_cases.py` | Testes de decisão e execução isolada de casos escritos pelo agente |
| Motor Python 3.9+ | `engine/test_author.py` | Aciona o Codex CLI para escrever o teste que falta após a aprovação |
| Motor Python 3.9+ | `engine/work_sources.py` | Consulta grafos e repositórios locais para identificar o que o projeto desenvolve |
| Motor Python 3.9+ | `engine/proposal_review.py` | Apresenta a recomendação e confere se o parecer fornecido corresponde à proposta |
| Motor Python 3.9+ | `engine/second_opinion.py` | Pede a um modelo de outra empresa que conteste a proposta. Desligado até você ligar |
| Motor Python 3.9+ | `engine/mac_notice.py` | Mostra a proposta pendente sobre o agente em uso no macOS |
| Motor Python 3.9+ | `engine/notice_delivery.py`, `engine/notice_channels.py` e `engine/desktop_notice.py` | Registram a entrega dos lembretes e tentam avisar pela área de trabalho se o envio falhar |
| Motor Python 3.9+ | `engine/preferences.py` | Controla a segunda opinião e os avisos na área de trabalho |
| Motor Python 3.9+ | `engine/skills_doctor.py` | Valida cabeçalho YAML, scripts locais e atalhos; avisa quando um comando que a skill chama muitas vezes não está no `PATH` |
| Motor Python 3.9+ | `engine/skills_link.py` | Criador seguro de atalhos simbólicos por skill com verificação de colisões |
| Motor Python 3.9+ | `engine/project_rules.py` | Inclui, atualiza ou remove as regras de avaliação no arquivo de instruções escolhido |
| Motor Python 3.9+ | `engine/stocktake.py` | Comandos `scan`, `quick-diff` em menos de 1 segundo e `save-results` atômico |
| Motor Python 3.9+ | `engine/separar.py` | Inclusão seletiva por linha (`--append --prepare`) no índice do Git para arquivos `SKILL-LOG.md` compartilhados |
| Skills centrais | `skills/{skill-match,skill-end,skill-creator,skill-stocktake}` | Quatro fluxos portáveis abaixo de 450 linhas seguindo Divulgação Progressiva |
| Robô local | `engine/local_steward.py` | Relatórios em HTML sem internet e entrega semanal no macOS, Windows e Linux |
| Robô de equipe | `steward-bot/` | Fase 2 opcional construída sobre `@grok/agent-sdk` |

## Matriz de Capacidades por Agente

| Capacidade | Antigravity | Claude Code | Cursor | Codex, Grok Build e Hermes |
|---|---|---|---|---|
| 4 skills centrais | Automático (plugin) | Automático (plugin) | Via `./install.sh` (`~/.claude/skills`) | Via `./install.sh` |
| `rules/AGENTS.md` | Plugin ou `AGENTS.md` | Incluir em `CLAUDE.md` | Incluir em `AGENTS.md` | Incluir em `AGENTS.md` |
| Roteamento pré-passo (`skill-match`) | Hook automático | Hook automático | Via `AGENTS.md` | Via `AGENTS.md`. Hook opcional no Grok Build |
| Registro de uso | Nativo (`hooks.json`) | Nativo (`.claude-plugin/hooks.json`) | Hook opcional | Integração opcional no Grok Build e no Hermes. Declaração no Codex |
| Detecção de correções por hook | Sim | Sim | Não | Opcional no Grok Build |
| Avaliação das skills durante a tarefa | Regras e segunda conferência | Regras e segunda conferência | Regras e lembrete opcional | Regras para todos. Segunda conferência opcional no Grok Build e no Hermes |
| Cadastro de teste funcional preparado | Ao aprovar | Ao aprovar | Ao aprovar | Ao aprovar |
| Criação do teste que falta quando a proposta oferece o uso do Codex | Codex CLI | Codex CLI | Codex CLI | Codex CLI |
| Segundo agente para revisão independente | Opcional | Opcional | Opcional | Opcional |
| Segunda opinião do modelo de outra empresa | Opcional. Codex | Opcional. Codex | Opcional. Só pode baixar a recomendação | Opcional. Claude para o Codex e o Grok Build. No Hermes, só pode baixar a recomendação |
| Lembretes de abertura | Terminal ou aplicativo | Mensagem da sessão | — | Notificação do Grok Build e terminal do Hermes com as integrações |
| Aviso no macOS | Sim | Sim | Sim | Codex, Grok Build e Hermes em terminal compatível |
| `skills_doctor`, `stocktake` e `SKILL-LOG` | Nativo | Nativo | Nativo | Nativo |

## Como a proposta chega até você

1. **Seu agente identifica onde a mudança seria útil.** Ele consulta primeiro o grafo do projeto atual, que mostra como as partes do sistema se conectam. Se o grafo faltar ou não ajudar, ele examina o repositório local. Também pode consultar o histórico de uso das skills e as observações das sessões. Se não houver histórico, o que o agente verificou na própria tarefa pode bastar.
2. **O agente põe a ideia à prova.** A mudança é necessária? Resolve o problema? Qual tarefa se beneficia? Quando há outro agente disponível, ele faz uma revisão independente. Caso contrário, o próprio agente examina a proposta. Mesmo o comando simples `--propose` gera uma recomendação local e deixa a decisão em aberto.
3. **Você lê o parecer e decide.** Use `python3 engine/session_learning.py --pending` para ler as propostas em aberto ou `--show SLUG` para consultar uma pelo identificador completo. A opção `--pending --json` gera um resumo para outras ferramentas.

**Trabalha em vários repositórios?** Use `--work-context` para consultar as fontes locais. Repita `--repository CAMINHO` ou `--graph ARQUIVO` para indicar os projetos e grafos relevantes. O [guia de revisão](docs/proposal-review.md) mostra como selecionar as evidências para o parecer.

**A recomendação aparece na hora de decidir, inclusive nas propostas antigas.** Na janela, ela fica acima dos detalhes. No terminal, aparece junto à pergunta de decisão. O parecer explica em palavras simples o que muda, como isso ajuda no seu trabalho e por que a recomendação é **aprovar** ou **rejeitar**. Se faltarem informações, o parecer aponta a dúvida. O histórico e as decisões anteriores ficam preservados. Em outras ferramentas, use `decision_summary` de `--show SLUG --json` para exibir o parecer e `recommendation` de `--pending --json` para consultar a recomendação.

### Peça uma segunda opinião antes de decidir

**Desligada até você ligar.** O agente pode não perceber um erro na própria proposta. Com esta opção, o Skill-Forge pede a um modelo de outra empresa que tente derrubá-la. As propostas escritas com o Claude vão para o Codex. As escritas com o Codex ou o Grok vão para o Claude. É preciso ter o Codex CLI ou o Claude Code instalado e conectado à sua conta.

```bash
python3 engine/preferences.py second-opinion on    # diz o que será enviado e pede a sua confirmação
python3 engine/preferences.py second-opinion off
```

| Quem discorda | O que muda no cartão |
|---|---|
| Um modelo de outra empresa | A recomendação, para cima ou para baixo |
| Um modelo da mesma empresa do autor, ou qualquer modelo quando o autor é desconhecido | Só pode baixar a recomendação para **rejeitar** |
| Uma conferência do Skill-Forge, como um teste que falhou ou uma skill que mudou | Vence sempre. Nenhum modelo a afasta |

**O voto continua sendo seu.** O cartão diz quem contestou e mostra a principal objeção. A opinião do autor continua nos detalhes. O trabalho corre em segundo plano, e o cartão avisa quando ainda não há resposta. Depois de uma falha, o kit espera cada vez mais antes de tentar de novo e para após quatro rodadas para a mesma versão da proposta. Uma falha posterior nunca apaga uma resposta já gravada. Desligar a opção interrompe novos pedidos e mantém as respostas que você já tem. Veja [o que sai do seu computador](#dados-e-provedores).

### Veja a proposta onde você trabalha, no Mac

**No macOS, um pequeno cartão permite que você continue trabalhando.** Ele pode aparecer sobre o Codex, o Antigravity, o Claude Code, o Cursor ou um terminal compatível em que um agente esteja rodando, inclusive o Grok Build e o Hermes. Mostra o que muda, por quê, a recomendação e a principal objeção, quando disponível. **Ler e decidir** abre a janela de revisão. **Adiar** silencia aquela versão por quatro horas.

O cartão de revisão fica no Mac. A mesma preferência controla o aviso de reserva no macOS, no Windows e no Linux. Ambos vêm ligados. Se você desligá-los, os lembretes no aplicativo e no terminal continuam disponíveis.

```bash
python3 engine/preferences.py notice off
python3 engine/preferences.py notice on
```

### Experimente o kit sem interromper seu trabalho

**O agente continua aprendendo durante o ensaio.** No macOS, no Windows e no Linux, as propostas de uma fila temporária ficam fora dos lembretes de abertura, da contagem do Claude Code e da segunda opinião automática. No Mac, o cartão flutuante também fica fechado. Use `--pending` para consultar a lista completa e `--review` para abrir a revisão.

**Veja o que precisa da sua decisão.** Com as [integrações ativas](docs/review-coverage.md#opening-reminders), o lembrete mostra a quantidade e até três códigos de proposta. O Grok Build registra uma notificação e o Claude Code recebe uma mensagem de abertura. O Antigravity envia o aviso ao aplicativo ou escreve direto no terminal. No Hermes local, a primeira pergunta aciona a mensagem no terminal. Você não precisa pedir ao agente que repita a lista.

**O aviso chegou?** Rode `python3 engine/session_learning.py --notice-history --json` para ver as últimas tentativas. Por exemplo, `emitted` indica que o kit enviou a mensagem. A escrita no terminal ou uma janela visível pode confirmar `displayed`. Nenhum desses estados comprova que alguém leu. No Grok Build, use `--notice-history --grok-session UUID` com o identificador da sessão para consultar o registro do próprio aplicativo.

**Um único aviso de reserva se o envio falhar.** O Skill-Forge agrupa falhas simultâneas da mesma proposta e confere de novo se houve decisão, alteração ou adiamento. Sem acesso ao histórico local, o kit ainda envia o lembrete direto, mas não consegue acionar o aviso de reserva. A simples falta de confirmação nunca dispara outro aviso. Mesmo sem uma área de trabalho disponível, você pode consultar a fila. O agente continua avaliando as skills e propondo melhorias.

Ao escolher **Adiar**, você silencia aquela versão por quatro horas em todos os agentes que compartilham a fila. As demais propostas continuam chegando. Para conferir, rode `python3 engine/session_learning.py --pending --json` (no Windows, use `py -3`). O campo `pending` conta tudo o que aguarda decisão. O campo `notice_count` conta o que pode aparecer agora. Uma proposta real de criação de teste funcional segue as mesmas regras de qualquer outra melhoria.

Para fazer um [ensaio](docs/automatic-review.md) fora da pasta temporária, use uma pasta de dados separada e defina `SKILLFORGE_REHEARSAL=1` nessa sessão. Mantenha a fila do dia a dia em uma pasta permanente para continuar recebendo os avisos e as segundas opiniões que você escolheu.

## O que acontece quando você aprova

**1. Veja exatamente o que vai mudar.** As [regras do projeto](rules/AGENTS.md) orientam o agente a testar uma cópia com um exemplo concreto e incluir o resultado na proposta. O parecer pode apontar que a edição anexada deixa o programa original intacto, mesmo que o agente tenha relatado sucesso no teste. Só uma pessoa pode aprovar. Se você já usava o kit, atualize as regras com `--rules-only` e inicie uma nova sessão.

**2. Aprove uma vez.** Abra a janela com o identificador completo da proposta. Informe seu nome na primeira vez e, se quiser, um motivo. Para uma edição preparada, escolha **Aprovar e aplicar**. A fila local continua funcionando mesmo depois que a janela fecha. Para uma ideia que ainda precisa de uma edição, como uma sugestão da segunda conferência, a opção é **Aprovar**. Nesse caso, o agente ativo precisa preparar, testar e aplicar a mudança.

```bash
python3 engine/session_learning.py --show "<slug>"
python3 engine/session_learning.py --review "<slug>"
python3 engine/session_learning.py --receipt "<slug>"
```

**Você aprovou e a mudança ainda não chegou à skill?** Execute `python3 engine/session_learning.py --review` para ver as propostas em votação e, em seguida, as instalações pendentes. Mesmo sem votos em aberto, você pode conferir as falhas. Depois de corrigir a causa, escolha **Retomar aplicação** para usar o aceite original daquela mudança. Enter adia a ação. O motor cuida do que está na fila ou em execução.

**3. Confira o comprovante.** Use `--receipt "<slug>" --json` para consultar os detalhes. Depois de verificar a integridade do histórico, o kit responde a três perguntas.

| Pergunta | O que conferir |
|---|---|
| A melhoria foi instalada e registrada? | `applied` aparece como `true`. |
| Os testes cadastrados passaram na instalação? | `functional_verified` aparece como `true`. O estado `not_configured` indica que não havia testes cadastrados. |
| A melhoria resolveu o caso que motivou a proposta? | `effect_verified` aparece como `true`. O mesmo teste falhou antes e passou tanto na cópia proposta quanto na instalação. |

O campo `application.acceptance` mostra os três resultados. Se o exemplo já funcionava antes, o kit pode confirmar que continua funcionando. A correção fica sem comprovação. Quando o teste examina a ordem das instruções, a conclusão vale para o documento. A resposta do agente pode variar de uma conversa para outra.

Se o Skill-Forge recuperou a pasta original do Hermes, o comprovante mostra essa informação. No formato JSON, procure `Hermes` em `application.recovered_links`.

**Quer conferir o teste agora?** Na pasta do kit, troque `orders` pelo nome da sua skill. O primeiro comando lista os testes. O segundo os executa sem abrir uma proposta nem alterar a decisão. Para conferir um cadastro automático, procure também os dois resultados `detected` em `application.controls` no comprovante.

```bash
python3 engine/session_learning.py --list-tests --skill orders
python3 engine/session_learning.py --run-tests --skill orders --json
```

**Já tem um teste de confiança?** Você também pode cadastrar um arquivo Python que revisou, fora da pasta de skills. Esse teste roda com as suas permissões e recebe o caminho do `SKILL.md` instalado. Substitua o caminho e o nome da skill ou [experimente o exemplo de estoque](docs/automatic-application.md#a-small-rehearsal).

```bash
python3 engine/session_learning.py --register-test "/absolute/path/to/check.py" --skill orders --test-name stock
```

Se o arquivo do teste mudar, revise-o e cadastre-o de novo. Para remover o cadastro, use `--unregister-test stock --skill orders`. O [guia](docs/automatic-application.md#read-the-receipt) explica os resultados e como consultá-los com `--show "<slug>" --json` e `--verify-chain` em comandos separados.

**Para quem cria propostas pelo terminal.** Ao melhorar uma skill existente, `--text` sozinho ou `--text-from` agora fornece o parágrafo exato que será acrescentado. Para separar a explicação da instrução, use `--text` para explicar e `--instruction` para dizer o que entra na skill. Use `--change-from` para substituir um trecho contraditório, alterar outros arquivos ou criar uma skill. O [guia de aplicação automática](docs/automatic-application.md) mostra como incluir o teste do agente com `--tested` e as verificações automáticas com `--must-contain` e `--must-not-contain`. O motor trata comandos da proposta como texto. Se o teste isolado cobrir um programa Python da skill, o kit executa a versão instalada dentro do Docker.

**Se algo der errado**, o Skill-Forge preserva sua aprovação. Consulte o motivo em `--pending`. Se a pasta do Hermes sumiu, foi substituída ou redirecionada, o kit pausa a atualização e preserva os demais perfis. Restaure a pasta original ou, se o Codex estava indisponível, restabeleça o acesso. Depois, use `--retry "<slug>"` com o identificador completo da proposta. O kit reutiliza o teste anexado ou pede ao Codex que crie o teste que falta, se você aprovou essa opção.

**O kit pode retomar a aplicação quando uma falha temporária passa.** Se um teste funcional cadastrado retornar o código `75` ou exceder o limite de tempo durante a aplicação de uma melhoria preparada para uma skill existente, o Skill-Forge tenta restaurar a versão anterior. Se o problema persistir após duas tentativas e a restauração tiver sido concluída, o kit agenda novas tentativas em segundo plano. Sua aprovação continua valendo e você pode fechar o aplicativo em que aprovou a proposta. Consulte `--pending --json` ou `--receipt SLUG --json` para ver a próxima tentativa agendada.

Se o teste apontar um resultado errado ou as tentativas agendadas acabarem, confira a falha e corrija a causa antes de usar `--retry SLUG`. Depois de uma interrupção, como a reinicialização da máquina, use `--resume` na instalação original para retomar a fila. Veja [os critérios e prazos das tentativas automáticas](docs/automatic-application.md#automatic-retries).

**Quer ler a mensagem do teste?** Na pasta do kit, substitua `<slug>` pelo identificador completo da proposta. O comando apenas consulta os dados locais. A skill e a sua decisão permanecem como estavam.

```bash
python3 engine/session_learning.py --receipt "<slug>" --failure-output
```

**Ideias sem edição pronta.** Use `--suggestion-only` para registrar apenas uma ideia. Nesse caso, em propostas antigas sem edição ou quando o kit não encontra a skill, o agente da conversa deve implementar, testar e registrar a melhoria após o aceite. O terminal sozinho registra a decisão e mantém a aplicação em aberto. O relatório semanal apenas consulta a fila.

## A Trava de Aprovação e o Limite Dela

O comando `session_learning.py --decide` grava quem decidiu (`--by`), por quê (`--reason`) e se rodou num terminal. Ele recusa decisão sem nome, texto de exemplo copiado da documentação e agente que assina como ele mesmo. Isso torna cada decisão nominal e auditável, mas não autêntica: uma linha de comando não distingue uma pessoa de um agente que digita o nome dela.

A trava que o agente não atravessa é a revisão humana imposta pelo servidor de git. Se a sua equipe divide um repositório de skills:

1. Copie [`templates/CODEOWNERS`](templates/CODEOWNERS) para `.github/CODEOWNERS` nesse repositório e indique quem pode aprovar uma skill.
2. Proteja o ramo padrão: exija pull request, exija revisão dos Code Owners, descarte aprovações antigas e não permita contornar a regra.
3. Dê aos agentes de código uma conta própria no GitHub. Um agente que usa o seu login aprova como se fosse você.

## O Livro de Propostas

Cada passo de uma proposta (criada, aceita ou recusada, aplicada) vira uma linha em `$SKILLFORGE_DATA/state/ledger.jsonl`. Cada linha leva o hash da linha anterior, e um arquivo-âncora ao lado do livro guarda a contagem e o último hash. Os arquivos de proposta em `state/proposals/` são uma projeção do livro: `--decide` e `--applied` recusam a proposta cujo arquivo difere do livro ou que o livro nunca registrou, de modo que um arquivo editado à mão não atravessa a trava de aprovação. O `--applied` também recusa enquanto o `SKILL-LOG.md` não tiver uma linha com o identificador (slug) da proposta.

```bash
python3 engine/session_learning.py --verify-chain   # 0 íntegro, 2 achou problema, 1 nada a verificar
```

O `skills_doctor.py` roda a mesma checagem quando confere a máquina (sem `--no-globals`). As propostas anteriores à 1.4.0 entram no livro como estão, quando a primeira proposta ou decisão o inicia; cada uma fica registrada como `adopted`, e não como decisão que alguém acompanhou.

Um comando interrompido no meio não é dano. Criar uma proposta, decidir, anexar o teste e marcar como aplicada: cada um desses passos fica preparado ao lado do arquivo final, entra no livro e só então recebe o nome definitivo. O comando seguinte da fila, qualquer que seja, conclui o passo cuja linha está no livro, descarta aquele cuja linha não está e traz a âncora até a linha que uma gravação interrompida deixou sem ela, avisando no stderr. O diário de revisões (`state/reviews.jsonl`) é uma cadeia à parte e é fechado do mesmo modo, por qualquer comando da fila e por `--reviews`, `--reviewed`, `--use --task` e `--evidence`. O recibo de uma aplicação é um passo como os outros, e a linha dele decide também pelo efeito: com `applied` no livro, a edição ou o teste cadastrado ficam, e antes disso uma falha os desfaz. A aplicação que parou depois de instalar e antes do registro é encontrada no lugar pelo `--retry` ou pelo `--resume`: as conferências e os testes funcionais rodam de novo sobre o que está lá, nada é gravado duas vezes, e o recibo diz `resumed`. Fim cortado, registro editado e arquivo que o livro nunca registrou continuam recusados, assim como o primeiro registro de um livro novo quando não existe âncora nenhuma. O `skills_doctor.py` e o relatório semanal só leem: mostram a gravação interrompida até um comando da fila resolvê-la.

Se o histórico estiver danificado, o kit bloqueia novas propostas, decisões e aplicações. Preserve os arquivos danificados. Restaure as propostas, `ledger.jsonl`, `ledger.jsonl.anchor.json` e o registro de mudanças a partir da mesma cópia de segurança confiável. Em seguida, rode `--verify-chain`. A versão 2.0 exige o histórico para reconhecer a decisão humana sobre uma proposta com parecer.

O nível, dito sem rodeio: o livro revela acidente, fim cortado e edição descuidada. Quem controla a pasta de dados consegue reescrever o livro e a âncora juntos. Para um registro que resista a isso, guarde as skills num repositório cujas revisões o servidor de git imponha (veja acima).

## Privacidade

A conferência local compara a saída do programa e a resposta do agente em memória. O registro automático guarda sinais como contagens, falhas e identificadores calculados para a tarefa. A saída completa fica fora desse registro. As justificativas e propostas que o agente escreve são salvas localmente.

Por padrão, os ganchos guardam de cada pedido o tamanho e um hash curto, nunca o texto. Defina `SKILLFORGE_LOG_PROMPTS=1` para guardar também os primeiros caracteres do pedido que corrigiu uma skill ou que nenhuma skill atendeu; qualquer outro valor mantém o padrão. Para apagar o texto guardado antes, inclusive por versões anteriores à 1.4.0:

```bash
python3 engine/session_learning.py --purge-prompts
```

As notas de agente gravadas com `--observe` não são texto de pedido e ficam. Um arquivo de telemetria é trocado por um novo quando passa de um limite de tamanho; ficam algumas gerações anteriores (`ROTATED_GENERATIONS` em `engine/paths.py`) e as mais antigas são apagadas. Cada pedido lê só o fim de cada arquivo.

## Dados e provedores

O motor Python guarda a telemetria, as propostas, o livro, o índice do roteador e os vereditos do inventário em `SKILLFORGE_DATA`, na sua máquina. Ele não inclui uma API de modelo.

**Quando o Codex escreve o teste que falta**, o Skill-Forge chama o Codex CLI instalado no seu computador. Ele pode enviar ao provedor do Codex o arquivo `SKILL.md` e os módulos Python indicados nele por caminhos como `scripts/vagas.py`. Essa opção vem ativada nas novas propostas automáticas de teste que trazem esse aviso. Testes já preparados e tabelas de decisão dispensam essa chamada. Para desativá-la, defina `SKILLFORGE_TEST_AUTHOR=off` no ambiente que executa o Skill-Forge antes de aprovar.

**Quando você liga a segunda opinião**, o Skill-Forge aciona o Codex CLI ou o Claude Code do seu computador, com as contas conectadas neles. Para cada proposta pendente, ele pode enviar à OpenAI ou à Anthropic a proposta, a evidência escrita pelo agente, a edição e o `SKILL.md` que ela mudaria. Antes do envio, ele retira chaves de formato conhecido, números longos, endereços de e-mail e o caminho da sua pasta pessoal. Ele não reconhece nomes nem outros textos privados. Cada pedido usa a cota do seu próprio plano. A opção vem desligada, e só uma confirmação em um terminal ou `SKILLFORGE_SECOND_OPINION=on` a liga. Para interromper, rode `python3 engine/preferences.py second-opinion off` ou defina `SKILLFORGE_SECOND_OPINION=off`.

Os testes Python que você cadastra manualmente rodam com as permissões da sua conta. Cadastre apenas código em que confia. Os testes escritos pelo agente rodam em um ambiente Docker local, sem rede nem pastas compartilhadas.

Um teste que falha pode exibir dados sensíveis. O Skill-Forge guarda [uma quantidade limitada de informações sobre a falha](docs/automatic-application.md#local-evidence-of-a-rejection) na pasta de estado local. Trate as mensagens dos testes como dados e revise o conteúdo antes de compartilhá-lo. A cada nova reprovação ou aplicação bem-sucedida, o kit apaga os registros de falhas com mais de 30 dias e conserva no máximo os 40 mais recentes.

Seu ambiente controla quais modelos recebem as consultas e onde eles rodam. Mantenha o resultado de `--work-context` em ambiente privado. Envie ao revisor apenas a proposta com os fatos verificados e suas referências. Exclua nomes, caminhos privados, segredos, mensagens e transcrições. Mantenha arquivos privados fora das pastas que o robô de equipe pode ler.

O robô de equipe opcional usa os serviços abaixo.

| O que sai da máquina | Para onde vai | Quando |
|---|---|---|
| Texto dos fios do Slack, diffs e comentários de pull requests, os arquivos que o robô lê nas pastas permitidas e os relatórios do motor | Cursor, que roda o ciclo do agente e chama o modelo de `SKILLFORGE_MODEL` (padrão `grok-4.7`; o identificador do modelo também escolhe o fornecedor dele) | A cada turno do robô |
| O repositório do robô e os dados dele | Cursor, na hospedagem gerenciada (`agent-sdk deploy`); o modo de privacidade da Cursor passa a valer para as chamadas ao modelo | Enquanto o robô estiver publicado |
| Resumos e respostas em fio | O canal do Slack em `SKILLFORGE_SLACK_CHANNEL` | Toda semana, ou quando alguém pede |
| Revisões, comentários, o ramo do relatório semanal e o pull request dele | O pull request em revisão e o repositório em `SKILLFORGE_GITHUB_REPO` | Na revisão e toda semana |

Na execução própria (`agent-sdk serve`), o repositório fica no seu servidor; as chamadas ao modelo continuam indo para a Cursor, que roda o ciclo. O SDK não tem uma opção separada de provedor: escolher o modelo é escolher quem recebe os pedidos.

## Roteamento e Uso

O `skill_match.py` dá a cada skill o cosseno entre o pedido e o nome e a descrição da skill, de 0 a 1. Palavras do pedido que nenhuma skill usa ficam de fora, palavras funcionais ("to", "what", "de") são ignoradas, e uma palavra com hífen conta também pelas partes. Uma skill abaixo de `0.10` não aparece; o gancho do pedido sugere skills a partir de `0.20`. Os dois cortes foram fixados sobre os pedidos rotulados de `tests/test_router_ranking.py`, que falham quando uma mudança faz um pedido cruzar a linha. O índice salvo leva versão e é refeito quando a do motor muda. As palavras são reduzidas a uma raiz curta, em inglês e em português, então "create" casa com uma descrição que diz "creating", e "auditar" com uma que diz "audit". Uma raiz de três letras fica inteira, e por isso "criando" não chega a "criar".

Pedidos para comparar o motor instalado do Skill-Forge com uma versão publicada têm prioridade sobre os limites de pontuação. Sem rede, o roteador procura primeiro `allla-defeitos-loop` e depois `systematic-debugging`. Se nenhuma estiver instalada, recomenda reproduzir a diferença em uma cópia. Pedidos para criar uma skill continuam seguindo a classificação habitual.

O uso que o `stocktake.py scan` mostra (`7d`, `30d`) conta sessões, não leituras: uma skill aberta três vezes na mesma sessão é um uso, e as leituras de `SKILL.md` feitas durante um inventário não contam como uso. Os blocos que o ambiente cola no pedido, como lembretes do sistema e avisos automáticos, não roteiam nem contam como correção.

## Variáveis de Ambiente (Sobrescritas Opcionais)

| Variável | Padrão | Finalidade |
|---|---|---|
| `SKILLFORGE_ROOT` | pasta do kit que contém `engine/` | Raiz da instalação do kit. O motor nunca lê `~/.skillforge/root`; esse arquivo é o último recurso dos trechos de shell dentro das skills |
| `SKILLFORGE_DATA` | `~/.skillforge` (ou `PLUGIN_DATA`) | Pasta base para estado, logs e índice |
| `HERMES_HOME` | `~/.hermes` | Caminho absoluto do perfil do Hermes. O instalador cria os atalhos das skills em `skills/skill-forge` dentro desse perfil. |
| `SKILLFORGE_STORE` | Acervo salvo pela instalação, depois `$SKILLFORGE_DATA/skills` com skills ou `<root>/skills` | Define o acervo da sessão. A opção explícita `--store` tem prioridade. A instalação universal salva a seleção em `$SKILLFORGE_DATA/active-store.json`. |
| `SKILLFORGE_LOG` | `$SKILLFORGE_DATA/SKILL-LOG.md` | Log somente acréscimo de alterações |
| `SKILLFORGE_HIGH_IMPACT` | não definida | Nomes das skills sensíveis, separados por vírgulas, para propor um teste após uma tarefa confirmada |
| `SKILLFORGE_TEST_AUTHOR` | `codex` | Use `off` para desativar a chamada automática ao Codex quando faltar o teste. O agente da conversa ainda pode prepará-lo. |
| `SKILLFORGE_SECOND_OPINION` | não definida (desligada) | `on` permite que o Skill-Forge envie as propostas pendentes ao modelo de outra empresa. `off` interrompe o envio. As duas prevalecem sobre a escolha gravada por `engine/preferences.py`. Veja Dados e provedores |
| `SKILLFORGE_NOTICE` | não definida (ligado) | `off` desliga o cartão do Mac e o aviso de reserva na área de trabalho. Prevalece sobre a escolha gravada |
| `GROK_HOME` | `~/.grok` | Onde consultar os avisos locais da conversa atual do Grok ou da sessão que você selecionar |
| `LOCALAPPDATA` | definida pelo Windows | O kit pode guardar recibos de entrega numa pasta privada dentro da pasta Temp do usuário |
| `SKILLFORGE_HERMES_SESSION` | interna | O plugin do Hermes fornece uma identificação resumida da sessão para evitar repetições |
| `DISPLAY`, `WAYLAND_DISPLAY` e `DBUS_SESSION_BUS_ADDRESS` | definidas pelo Linux | Identificam a tela e o serviço local de notificações |
| `GROK_HOOK_EVENT` | definida pelo Grok Build | Identifica o evento atual, como a abertura da conversa. Você não precisa configurá-la. |
| `SKILLFORGE_HERMES_PID` | uso interno | A integração do Hermes identifica seu processo para o cartão do Mac nesta sessão. Você não precisa configurar nada. |
| `SKILLFORGE_REHEARSAL` | não definida | `1` pausa os lembretes, a contagem automática, o cartão do Mac e as segundas opiniões nesta sessão. Use uma fila separada. |
| `SKILLFORGE_LOG_PROMPTS` | não definida (desligado) | `1` guarda os primeiros caracteres dos pedidos corrigidos e dos sem skill; veja Privacidade |
| `SKILLFORGE_STATE` | `$SKILLFORGE_DATA/state` | Telemetria, propostas e o livro de propostas |
| `SKILLFORGE_RESULTS` | `$SKILLFORGE_DATA/stocktake-results.json` | Vereditos do inventário |
| `PLUGIN_ROOT`, `CLAUDE_PLUGIN_ROOT` | definidas pelo ambiente | Raiz do kit quando ele roda como plugin do Antigravity ou do Claude Code; `SKILLFORGE_ROOT` prevalece |
| `SKILLFORGE_MODEL` | `grok-4.7` | Robô: o modelo em que ele roda, que também escolhe o fornecedor do modelo; veja Dados e provedores |
| `SKILLFORGE_MODEL_PARAMS` | os do modelo padrão | Robô: parâmetros do modelo em pares `chave=valor` separados por vírgula; uma lista malformada impede o robô de subir |
| `SKILLFORGE_PYTHON` | `python3` | Robô: o Python que roda o motor |
| `SKILLFORGE_ENGINE_DIR` | `<root>/engine` | Robô: onde estão os scripts do motor |
| `SKILLFORGE_ALLOWED_ROOTS` | não definida | Robô: pastas extras que ele pode ler, separadas como no `PATH` |
| `SKILLFORGE_SLACK_CHANNEL` | não definida | Robô: o único canal do Slack em que ele publica |
| `SKILLFORGE_GITHUB_REPO` | não definida | Robô: o único repositório em que ele abre pull requests (`dono/repo`) |

## Códigos de Saída

Todo comando do motor responde com um de três códigos, para que um script ou um passo de CI saiba o que corrigir:

| Código | Significado | Exemplos |
|---|---|---|
| `0` | O comando funcionou. | `--propose` gravou uma proposta para decisão humana. |
| `1` | Não conseguiu rodar, então nada foi julgado. | acervo não encontrado, acervo vazio, arquivo de entrada ilegível, falha do `git` |
| `2` | Rodou e recusou a entrada por regra. | uma skill quebra uma regra, `--check` acha colisão, lote inválido, decisão sem `--by` |

Antes da 1.3.0, `skills_doctor.py`, `skills_link.py --check` e `separar.py` saíam com `1` ao recusar. Quem só confere se o código é diferente de zero não é afetado.

## Verificação Local

```bash
python3 -m unittest discover -s tests -v
python3 engine/skills_doctor.py --store skills --no-globals
python3 tools/mutants.py      # planta defeitos conhecidos numa cópia; todos precisam ser pegos
python3 tools/bench.py        # mede as velocidades que a documentação publica (veja docs/claims.md)
```

O [GitHub Actions](.github/workflows/ci.yml) verifica cada pull request e cada push na `main`. A bateria de Python roda no Linux com 3.9 e 3.13 e no Windows com 3.13. O Linux também verifica a execução isolada no Docker. No macOS, a verificação cobre a janela de decisão, o trabalho em segundo plano e o ciclo de testes funcionais. O robô opcional de equipe usa Node 22.13 ou superior.

Antes dos testes de mutação, rode `npm ci --ignore-scripts` em `steward-bot/`. Depois de alterar o motor, rode `python3 tools/bench.py --write` e inclua `docs/claims.md` no commit. O CI confere as medições salvas.

## Fase 2 — Robô de Equipe (`steward-bot/`, `@grok/agent-sdk`)

Para times que mantêm um repositório compartilhado de skills, a pasta `steward-bot/` traz um guardião autônomo endurecido sobre `@grok/agent-sdk`:

- **Execução endurecida (`bot/agent.ts`):** ferramentas nativas restritas a leitura (`read`, `grep`, `glob`, `ls`), `local: { sandbox: true }`, contenção de caminhos em `bot/lib/engine.ts` (`SKILLFORGE_ALLOWED_ROOTS` para diretórios extras) e ausência de diário de memória compartilhado entre canais (impedindo vazamento de mensagens privadas do Slack para pull requests públicos do GitHub).
- **Agenda semanal (`bot/schedules/weekly-stocktake.ts`):** dispara toda segunda-feira às `12:00 UTC` (`0 12 * * 1`), executa `run_skills_doctor`, `run_stocktake_audit` e `list_pending_proposals` sem consumir tokens de modelo, protege contra execução dupla com gravação condicional CAS no `host.kv` e só abre thread no Slack (`buildSlackAuthContext`) quando há achados acionáveis. Uma conferência que não examinou nada conta como achado. As skills são comparadas pelo conteúdo com o último relatório semanal, que o robô guarda como memória própria: ele nunca grava veredito no lugar de uma pessoa. Exige `SKILLFORGE_SLACK_CHANNEL` para envio ao Slack e não marca a semana como concluída em caso de falha transitória, permitindo reintento limpo.
- **Canal GitHub (`bot/channels/github.ts`):** usa `cursorAccount: true` combinado com `checks: true` (elevando a permissão para `contents-write` sem fixar repositórios no código), pagina todos os arquivos do pull request para revisar alterações em `skills/`, `SKILL.md` ou `SKILL-LOG.md`, bloqueia comentários de outros bots e responde a menções `@skill-forge-steward` por meio de `submit_skill_pr_review`. Só comentário de dono, membro ou colaborador do repositório o aciona. O GitHub mostra como contribuidor quem tem a participação na organização marcada como privada; essa pessoa precisa ser colaboradora ou tornar a participação pública.
- **Canal Slack (`bot/channels/slack.ts`):** usa `envPrefix: "SKILLFORGE"` (`SKILLFORGE_SLACK_BOT_TOKEN` e `SKILLFORGE_SLACK_APP_TOKEN`) com `toolApprovals: true`.
  - **Nota sobre aprovação por botão:** os botões interativos Aprovar e Recusar para ferramentas marcadas com `needsApproval` (`open_stocktake_pr`) operam em Socket Mode (`npx agent-sdk serve`). Em hospedagem gerenciada v2 (`npx agent-sdk deploy`), aprove chamadas estacionadas pelo painel ou pela API do Cursor, ou conecte manipuladores próprios em `onBlockAction`.
- **6 ferramentas de servidor (`bot/tools/`):**
  - Somente leitura (`effect: "read"`): `run_skills_doctor` (responde `ok`, `failed` ou `no_data`; em sessão de pull request, confere as skills alteradas no commit de cabeça, baixando só o texto de cada `SKILL.md` e nunca um roteiro), `run_stocktake_audit` (sinaliza skills com `450` linhas ou mais) e `list_pending_proposals`.
  - Escritas governadas: `post_slack_digest` (`idempotent`, exceto com `force: true`, deduplicado por semana no KV; só para `SKILLFORGE_SLACK_CHANNEL`), `open_stocktake_pr` (`effect: "write"`, `needsApproval: true`, deduplicado no KV e no GitHub; só para `SKILLFORGE_GITHUB_REPO`) e `submit_skill_pr_review` (`effect: "write"`, travado no pull request da sessão e no commit que a conferência examinou; pede mudanças ou comenta e nunca aprova: a aprovação fica com um revisor humano).
  - **Pedidos de mudança antigos:** como o robô não aprova, ele retira o pedido que a conferência causou quando ela passa num commit novo. Pedido feito por outro motivo fica até uma pessoa dispensá-lo, e o mesmo vale onde o GitHub reserva esse direito a administradores. A ferramenta diz quais ainda travam.
- **Sessões do GitHub:** o texto ali vem de estranhos e as respostas são públicas; por isso `post_slack_digest`, `list_pending_proposals`, `run_stocktake_audit` e `open_stocktake_pr` são recusadas em sessão de pull request e de issue, e `run_skills_doctor` só responde sobre o pull request.
- **Pasta de dados:** o robô lê a mesma que o motor grava, `~/.skillforge` por padrão. Num servidor que não é a máquina da equipe, aponte `SKILLFORGE_DATA` para a pasta compartilhada; sem isso, propostas e contagens de uso saem vazias.

### Validar o `steward-bot/` Localmente (Sem Chave de API)

```bash
cd steward-bot
npm ci --ignore-scripts   # instala exatamente o que o package-lock.json fixa
npm run check
npm test
npx agent-sdk validate --dir .
npx agent-sdk info --dir . --json
npx agent-sdk tool call run_skills_doctor --dir . --input '{}'
npx agent-sdk tool call run_stocktake_audit --dir . --input '{}'
npx agent-sdk eval --dir . --list
```

### Conectar Slack, GitHub e Executar ou Publicar

Antes de apontar o robô para a equipe, ensaie uma vez num canal e num repositório de teste: o roteiro está em [`steward-bot/REHEARSAL.md`](steward-bot/REHEARSAL.md), com a parte que dispensa credenciais já executada. O resto não foi executado: até 19 de dezembro de 2026, o robô nunca postou num canal real do Slack nem revisou um pull request real.

```bash
cd steward-bot
npx agent-sdk login
npx agent-sdk slack create --dir . --prefix SKILLFORGE
npx agent-sdk slack doctor --prefix SKILLFORGE
# Obrigatório para qualquer envio ao Slack; o robô não tem outro canal:
export SKILLFORGE_SLACK_CHANNEL=C0123ABCDEF
# Obrigatório para pull requests de consolidação; o robô recusa outro repositório (dono/repo):
export SKILLFORGE_GITHUB_REPO=owner/skills-repo
# Execução própria em Socket Mode (suporta cartões interativos de aprovação no Slack):
npx agent-sdk serve --dir . --dev --cursor-events --repo owner/skills-repo
# Ou hospedagem gerenciada (aprovação pelo painel ou API do Cursor):
npx agent-sdk deploy --dir . --cursor-events-repo owner/skills-repo
```

## Identidade Visual

As duas versões do ícone em `1024×1024` (SVG vetorial e PNG) ficam em `assets/`:
- Claro (padrão): `assets/allla-skill-forge-light.png` e `assets/allla-skill-forge-light.svg`
- Escuro: `assets/allla-skill-forge.png` e `assets/allla-skill-forge.svg`

## Licença

MIT — consulte [LICENSE](LICENSE).
