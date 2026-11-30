# Sistema de Chat Distribuído — Prosa

**Disciplina:** Sistemas Distribuídos — CEFET-MG  
**Referência:** enunciado SD_TP_Final_2026, professora Michelle Hanne, 2026/1  
**Data dos ensaios desta entrega:** 24/11/2026 (modo local) e 28/11/2026 (Docker Compose)  
**Autor(es):** Alline Santos Ferreira, Pedro Henrique Estevam Vaz de Melo, Rávilla Noely dos Santos Moreira  
**URL do código-fonte:** https://github.com/ravsnoely1/sd-tp_final

## 1. Objetivo e escopo

O Prosa permite trocar mensagens privadas e em grupo por uma interface web. A solução separa usuários e autenticação da lógica de mensagens, mantém o histórico em banco de dados e distribui conexões entre réplicas do serviço de chat. O projeto foi desenvolvido em Python, com aiohttp no backend e HTML, CSS e JavaScript no frontend.

O escopo inclui cadastro, login, logout, criação de conversas, seleção dos participantes, envio em tempo real e consulta paginada do histórico. Os grupos guardam nome, participantes, responsável e data de criação. Cada mensagem registra autor, conteúdo, conversa e data/hora. Alteração de participantes, anexos e confirmação de leitura não fazem parte desta versão.

## 2. Decisões de projeto

O serviço de autenticação oferece endpoints HTTP para cadastro, login, validação de sessão, logout e listagem de usuários. As senhas são protegidas com scrypt e salt individual. Os tokens são aleatórios, têm validade de oito horas e são armazenados no banco somente como hash. O logout remove a sessão. No navegador, o token fica em sessionStorage.

O serviço de mensagens consulta a autenticação por HTTP antes das operações protegidas. As conexões WebSocket recebem a credencial no primeiro frame, evitando colocá-la na URL. O servidor revalida a sessão a cada envio e durante períodos ociosos. Além da autenticação, verifica se o usuário participa da conversa antes de permitir leitura ou envio.

A implantação proposta usa PostgreSQL para dados de usuários, sessões, conversas, participantes, mensagens e eventos. Os serviços compartilham a instância do banco, mas o código de autenticação administra suas próprias tabelas. Essa escolha simplifica a implantação acadêmica; não representa isolamento completo de armazenamento entre microsserviços.

O enunciado recomenda um banco NoSQL ou de tempo real para as mensagens. O projeto manteve um único banco relacional porque cada mensagem e o evento que a distribui entre as réplicas são gravados na mesma transação. Com bancos separados, essa garantia exigiria coordenação adicional entre eles.

Para execução sem Docker, existe um modo de laboratório com SQLite e processos independentes. Ele permite testar as interações no mesmo computador. O arquivo SQLite compartilhado não deve ser interpretado como solução para armazenamento entre máquinas distintas.

## 3. Comunicação e funcionamento distribuído

Na configuração Docker Compose, o Nginx encaminha requisições de autenticação a duas réplicas e conexões de chat às réplicas do serviço de mensagens. Novos endereços são resolvidos pelo DNS do Docker. Cada conexão WebSocket permanece no servidor que a aceitou até ser encerrada. A inclusão de novas réplicas amplia a quantidade de processos que podem manter conexões, sem exigir afinidade de sessão.

![Arquitetura da implantação com Docker Compose](img/arquitetura.png)

**Figura 1 — Arquitetura da implantação com Docker Compose**

O upstream de chat usa `max_fails=0`. Com `max_fails=1`, uma réplica que voltava depois de uma falha ficava marcada até o fim do primeiro WebSocket enviado a ela e, no ensaio, recebeu 1 de 100 conexões novas. Sem a marcação, uma réplica parada custa uma nova tentativa em outra réplica até o DNS ser reavaliado. O log de acesso registra a réplica que atendeu cada requisição (`$upstream_addr`), o que permite conferir o balanceamento.

O principal problema dessa distribuição é entregar uma mensagem quando remetente e destinatário estão em servidores diferentes. Para isso, a gravação da mensagem também insere um evento na mesma transação. Cada réplica consulta o log de eventos, identifica os participantes e transmite o evento aos seus próprios clientes. O intervalo normal de consulta é de aproximadamente 80 ms, sujeito ao tempo de banco e à fila de eventos.

As escritas usam um lock transacional global para ordenar os commits do log: advisory lock no PostgreSQL e transação de escrita no SQLite. Assim, o cursor de uma réplica não avança sobre um identificador cuja transação ainda não foi confirmada. Essa escolha facilita a correção, mas serializa escritas e limita o crescimento da vazão.

O cliente associa cada envio a um identificador. Repetições com o mesmo autor, identificador, conversa e conteúdo devolvem a mensagem já gravada. Isso evita duplicação quando uma confirmação se perde. Após desconectar, a interface tenta reconectar, recarrega as conversas e o histórico recente e reenvia os envios pendentes mantidos em memória. Fechar a aba descarta essas pendências. A confirmação `ack` significa que a mensagem foi persistida, sem garantir que o destinatário a leu.

## 4. Método de avaliação

Os testes unitários avaliam credenciais, revogação e expiração de sessões, validação de entradas, criação de grupos, autorização, persistência, paginação e repetição concorrente de um envio. Os testes de integração iniciam servidores HTTP reais em portas locais, com autenticação e duas réplicas de chat, e verificam o fluxo login–conversa–mensagem–histórico e a falha de uma réplica atrás do proxy. Os mesmos 14 testes rodaram no Windows e dentro da imagem Docker do serviço de chat. Os comandos de todos os ensaios estão no README.

O script de carga (`scripts/load_test.py`) cadastra usuários exclusivos e dispara os logins em tarefas concorrentes. Em seguida, mantém 100 conexões WebSocket autenticadas ao mesmo tempo, cria 20 grupos de cinco participantes e realiza três rodadas de envio. Cada usuário envia uma mensagem ao seu grupo em cada rodada, totalizando 300 mensagens, e uma mensagem privada adicional verifica o fluxo 1:1. Em rajada, cada rodada envia as 100 mensagens de uma vez; no modo cadenciado, as mensagens saem uma a uma, a 50 por segundo.

A verificação compara os identificadores de todas as mensagens e destinatários esperados, confere as confirmações de persistência e percorre o histórico. A latência de entrega é o intervalo entre o envio no cliente de teste e o recebimento do evento em cada destinatário; a latência de confirmação vai até o `ack` recebido pelo remetente. Ambas usam o relógio monotônico do mesmo processo e incluem fila, processamento e transporte local; não são medições de rede entre máquinas. A vazão é o número de mensagens dividido pela duração da fase de mensagens.

O ensaio de escalabilidade (`scripts/scalability.sh`) roda a carga com 1, 2 e 3 réplicas de chat e duas de autenticação, em ordem intercalada e três vezes, com um aquecimento descartado a cada mudança de escala. Foram feitas duas séries: sem limite de CPU e com 0,25 CPU por réplica de chat. O limite foi escolhido por calibração com uma réplica em rajada: com 1 CPU, a vazão (350,4 mensagens/s) ficou na faixa da série sem limite; com 0,5 CPU, caiu para 228,0; com 0,25 CPU, para 61,6, com a réplica no teto da cota (`results/scalability-cpu/calibration-*`). Com esse limite, cada réplica se comporta como um servidor de capacidade fixa, e o efeito de acrescentar réplicas pode ser medido.

O teste de navegador (`scripts/browser_test.py`) usa Playwright com Chromium contra o Nginx. Três usuários se cadastram pela interface, criam uma conversa privada e um grupo, trocam mensagens e recarregam a página. O teste confere que um usuário fora da conversa privada não a vê, salva capturas em 1280, 760 e 580 px e, por fim, derruba com `docker kill` a réplica de chat de um dos usuários.

O estudo de falhas (`scripts/failure_study.sh`) derruba uma réplica de chat, uma de autenticação e as duas juntas, rodando a carga completa logo após cada queda. Depois, para o PostgreSQL por pelo menos 8 s com um cliente WebSocket conectado, que envia mensagens antes, durante e depois da parada.

## 5. Resultados observados

### 5.1 Ambientes

O primeiro ensaio rodou no Windows, com Python 3.13, aiohttp 3.13.5, SQLite em arquivo local, um serviço de autenticação, dois processos de chat e o proxy Python round-robin. Os ensaios com containers rodaram em macOS 27.2.1 (arm64), com Docker 29.5.2 e Compose 5.7.0 em uma máquina virtual Colima de 4 CPUs e 8 GiB, compartilhada também pelos clientes de teste. As imagens usam Python 3.13.18, aiohttp 3.13.5, psycopg 3.3.2, PostgreSQL 17.12 e Nginx 1.28.3. Os registros de todas as execuções estão em `results/`.

### 5.2 Testes automatizados e implantação

Os 14 testes unitários e de integração passaram no Windows (`results/unit-integration.txt`) e dentro da imagem de chat, em 1,773 s (`results/unit-integration-docker.txt`). O Compose subiu PostgreSQL, duas réplicas de autenticação, duas de chat e o Nginx sem reinícios. Uma carga reduzida, com 10 usuários e 2 grupos, passou pelo Nginx com as 52 entregas esperadas e o histórico conferido (`results/load-docker-smoke.json`). No log do Nginx, cadastros e logins dividiram-se 5/5 entre as réplicas de autenticação, e os WebSockets, 5/5 entre as de chat (`results/balance-docker-smoke.txt`).

### 5.3 Carga com 100 usuários e 20 grupos

No primeiro ensaio, no Windows (execução `8f8ead03`, `results/load-local.json`), os 100 WebSockets dividiram-se 50/50, as 301 mensagens tiveram 301 confirmações e as 1.502 entregas esperadas foram observadas, com histórico conferido e nenhum erro. A mediana da latência de entrega foi 1.489,45 ms e o p95, 2.380,39 ms. As 1.502 entregas correspondem a 300 mensagens de grupo recebidas por cinco participantes, incluindo o remetente, mais a mensagem privada recebida pelas duas pessoas. Durante a preparação desse ensaio, o limite padrão de conexões do cliente HTTP do proxy local impediu chamadas HTTP após a abertura de 100 WebSockets; a configuração foi corrigida antes da execução registrada.

No Compose, as 18 execuções sem limite de CPU passaram, todas com 1.502 de 1.502 entregas, 301 confirmações e histórico conferido (`results/scalability/`). A Tabela 1 traz a mediana das três execuções de cada configuração.

**Tabela 1 — Compose sem limite de CPU (mediana de três execuções)**

| Réplicas de chat | Modo | Conexões por réplica | Entrega mediana (ms) | Entrega p95 (ms) | Confirmação mediana (ms) | Vazão (msg/s) |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 1 | rajada | 100 | 710,4 | 922,2 | 579,9 | 292,5 |
| 2 | rajada | 50/50 | 817,2 | 909,8 | 546,4 | 306,8 |
| 3 | rajada | 33/33/34 | 824,0 | 949,2 | 653,0 | 283,2 |
| 1 | cadenciado | 100 | 50,4 | 88,0 | 6,4 | 47,5 |
| 2 | cadenciado | 50/50 | 49,8 | 89,6 | 6,6 | 47,1 |
| 3 | cadenciado | 33/33/34 | 50,9 | 88,9 | 6,7 | 47,3 |

No modo cadenciado, a confirmação de persistência levou cerca de 6,5 ms, e a entrega mediana ficou em torno de 50 ms, com p95 entre 87,89 e 91,27 ms nas nove execuções. A diferença entre os dois valores é compatível com a espera pela próxima consulta ao log de eventos, feita a cada 80 ms. Em rajada, as 100 mensagens de cada rodada chegam juntas e entram em fila: a vazão ficou entre 265,9 e 320,6 mensagens/s com 1, 2 ou 3 réplicas, e a latência passou a refletir a espera nessa fila. Como a vazão não mudou com o número de réplicas, o limite está no caminho de escrita comum a todas elas: o lock global e a validação da sessão a cada envio.

### 5.4 Escalabilidade horizontal com CPU limitada

Com 0,25 CPU por réplica de chat, as 18 execuções também passaram com todas as entregas e confirmações (`results/scalability-cpu/`). A Tabela 2 resume os resultados.

**Tabela 2 — Compose com 0,25 CPU por réplica de chat (mediana de três execuções)**

| Réplicas de chat | Modo | Entrega mediana (ms) | Entrega p95 (ms) | Confirmação mediana (ms) | Vazão (msg/s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | rajada | 2.261,1 | 3.446,3 | 1.452,6 | 83,9 |
| 2 | rajada | 1.589,3 | 1.965,6 | 1.367,7 | 142,7 |
| 3 | rajada | 1.309,0 | 1.525,2 | 983,0 | 186,1 |
| 1 | cadenciado | 65,6 | 723,4 | 7,6 | 46,7 |
| 2 | cadenciado | 50,9 | 91,4 | 7,3 | 46,5 |
| 3 | cadenciado | 52,0 | 92,4 | 7,5 | 47,0 |

![Vazão e latência de entrega em rajada com 1, 2 e 3 réplicas de chat](img/escalabilidade.png)

**Figura 2 — Vazão e p95 da latência de entrega em rajada, por número de réplicas de chat**

A vazão em rajada cresceu de 83,9 para 142,7 mensagens/s com duas réplicas (1,70 vez) e para 186,1 com três (2,22 vezes), e o p95 da entrega caiu de 3.446,3 ms para 1.525,2 ms. No modo cadenciado, uma réplica saturou em duas das três execuções (p95 de 857,38 ms e 723,37 ms), enquanto duas ou três réplicas mantiveram o p95 entre 90,87 e 95,27 ms. O ganho de duas para três réplicas foi menor que o de uma para duas, o que é compatível com a aproximação do teto de escrita observado sem limite de CPU.

### 5.5 Interface no navegador

O teste de navegador passou em todas as etapas (`results/browser-docker.json`). Em uma única execução, as entregas medidas na interface foram de 182,8 ms na conversa privada, 32,7 ms e 33,7 ms no grupo e 34,7 ms após a falha. O terceiro usuário viu apenas o grupo. Depois de recarregar a página, a sessão continuou ativa e o histórico do grupo foi exibido. Com a queda da réplica `32f518f8a7e1`, que atendia os dois primeiros usuários, o segundo reconectou à réplica `964c15ad2125` em 1,398 s e exibiu a mensagem enviada durante a falha. As capturas em `results/screens/` mostram a lista e a conversa lado a lado em 1280 e 760 px e uma coluna por vez em 580 px.

<p align="center"><img src="../results/screens/chat-1280.png" alt="Interface em 1280 px" width="62%"> <img src="../results/screens/chat-580.png" alt="Interface em 580 px" width="25%"></p>

**Figura 3 — Interface do Prosa em 1280 px (lista de conversas e mensagens) e em 580 px (somente a conversa)**

### 5.6 Falhas de componentes

A Tabela 3 traz o estudo de falhas com a configuração atual do Nginx (`results/failure-docker-max-fails-0.txt`). Todas as cargas tiveram 1.502 de 1.502 entregas e 301 confirmações.

**Tabela 3 — Carga completa após cada falha**

| Cenário | Conexões por réplica | Entrega mediana (ms) | Entrega p95 (ms) | Respostas 5xx no Nginx | Tentativas repassadas |
| --- | --- | ---: | ---: | ---: | ---: |
| Uma réplica de chat derrubada | 100 | 719,19 | 899,90 | 0 | 0 |
| Uma réplica de autenticação derrubada | 50/50 | 631,18 | 879,91 | 0 | 1 |
| Uma de chat e uma de autenticação derrubadas | 100 | 663,85 | 912,82 | 0 | 20 |
| Após parada e retorno do PostgreSQL | 50/50 | 818,05 | 918,31 | 0 | 0 |

No cenário com duas quedas, o Nginx registrou 20 tempos esgotados ao conectar no endereço da réplica parada, antes de o DNS ser reavaliado. Cada conexão esperou o `proxy_connect_timeout` de 2 s e seguiu para a outra réplica, sem erro para o cliente.

Com o PostgreSQL parado, o `/health` das quatro réplicas e o login responderam 503. A mensagem enviada durante a parada recebeu erro 503 ("Autenticação indisponível.") e o WebSocket continuou aberto. Depois da volta do banco, o envio na mesma conexão foi aceito na sexta tentativa, 5,05 s após o início das novas tentativas, e o histórico continha as mensagens enviadas antes e depois da parada, sem a que falhou.

Na primeira execução do estudo, ainda com `max_fails=1`, todas as cargas também passaram, mas a réplica de chat reiniciada recebeu 1 de 100 conexões no cenário seguinte (`results/failure-docker.txt`). Esse resultado levou à mudança descrita na seção 3.

## 6. Limitações

O PostgreSQL e o gateway não possuem redundância nessa configuração. Uma falha nesses componentes, ou no único computador hospedeiro, interrompe o serviço. A parada do banco mostrou que os serviços voltam sozinhos quando ele retorna, mas não atendem durante a parada. Replicação do banco, failover do gateway e execução em múltiplos hosts são melhorias necessárias para ampliar a disponibilidade.

O lock global de escrita limita a vazão: sem limite de CPU, a carga em rajada não passou de 320,6 mensagens/s, qualquer que fosse o número de réplicas. Para ampliar a capacidade, devem ser avaliados pool de conexões (hoje cada operação abre uma conexão com o banco), redução da seção crítica de escrita, validação de sessão com cache por conexão e notificação de eventos pelo próprio banco no lugar da consulta a cada 80 ms. O log de eventos também não possui política de retenção.

Todos os containers e os clientes de teste dividiram a mesma máquina virtual de 4 CPUs, e o limite de 0,25 CPU por réplica emula servidores pequenos; os números não representam uma rede entre máquinas. Os testes unitários usam SQLite; o caminho do PostgreSQL foi exercitado pelas cargas, pelo teste de navegador e pelo estudo de falhas. O reenvio automático de mensagens pendentes após a reconexão não foi provocado nos testes. Uma exposição pública ainda requer HTTPS e proteção contra abuso e tentativas repetidas de login.

## 7. Atendimento aos requisitos

| Requisito do enunciado | Como foi atendido | Evidência |
| --- | --- | --- |
| Microsserviços de autenticação e de mensagens | Dois serviços em containers separados; o chat valida a sessão no serviço de autenticação por HTTP | Seções 2 e 5.2 |
| Comunicação em tempo real | WebSocket; p95 da entrega entre 87,89 e 91,27 ms com envios cadenciados | Seção 5.3 |
| Banco de dados para usuários e mensagens | PostgreSQL, com histórico paginado | Seções 2 e 5.2 |
| Replicação e balanceamento | Duas réplicas de autenticação e de 1 a 3 de chat atrás do Nginx; conexões divididas 50/50 e 33/33/34 | Seções 5.2 e 5.3 |
| Interface responsiva com lista de conversas e mensagens | Interface web conferida em 1280, 760 e 580 px | Seção 5.5, Figura 3 |
| Mensagens 1:1 e 1:N, grupos e persistência | Conversas privadas e grupos com nome, participantes, data/hora e mensagens gravados | Seções 5.3 e 5.5 |
| Testes unitários | 11 testes de credenciais, sessões, grupos, autorização e persistência | Seção 5.2 |
| Testes de integração | 3 testes entre autenticação e chat; teste de navegador entre a interface e os serviços | Seções 5.2 e 5.5 |
| Carga com 100 usuários simultâneos e 20 grupos | 36 execuções no Compose, todas com 1.502 de 1.502 entregas | Seções 5.3 e 5.4 |
| Escalabilidade horizontal | Vazão 1,70 vez maior com duas réplicas e 2,22 vezes com três, com CPU limitada | Seção 5.4, Figura 2 |
| Alta disponibilidade | Carga completa sem erros após a queda de réplicas de chat e de autenticação | Seção 5.6 |

## 8. Conclusão

O Prosa atende aos requisitos do enunciado com dois serviços independentes, WebSocket, PostgreSQL e réplicas atrás do Nginx. A latência de entrega ficou abaixo de 100 ms no p95 com envios cadenciados, desde que as réplicas não estivessem saturadas, e cresce sob rajadas, limitada pela escrita serializada no banco. Acrescentar réplicas aumenta a vazão enquanto as réplicas são o gargalo; a partir daí, o limite passa a ser o lock global de escrita. O banco e o gateway seguem como pontos únicos de falha.

## Referências

- Enunciado fornecido: *Sistemas Distribuídos — Trabalho Final: Sistema de Chat Distribuído*, CEFET-MG, 2026/1.
- aiohttp. *Server Reference*. https://docs.aiohttp.org/en/stable/web_reference.html
- Psycopg. *Basic module usage*. https://www.psycopg.org/psycopg3/docs/basic/usage.html
- Psycopg. *Row factories*. https://www.psycopg.org/psycopg3/docs/advanced/rows.html
- nginx. *Module ngx_http_upstream_module*. https://nginx.org/en/docs/http/ngx_http_upstream_module.html
