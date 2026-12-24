# FRIDAY — assistente pessoal por voz, com segurança em primeiro lugar

![status](https://img.shields.io/badge/status-em%20construção-orange)
![python](https://img.shields.io/badge/python-3.12-blue)
![testes](https://img.shields.io/badge/testes-29%20passando-brightgreen)
![licença](https://img.shields.io/badge/licença-MIT-lightgrey)

> **Projeto em construção.** Funciona no dia a dia, mas a arquitetura e as funções ainda estão evoluindo.

FRIDAY é uma assistente pessoal no estilo J.A.R.V.I.S. para Windows: um aplicativo de desktop que acorda quando você diz **"Friday"**, conversa por voz, cuida da agenda, do financeiro e do computador e opera programas e abas do navegador.

A proposta central é **autonomia com controle**: a IA pode ler e analisar à vontade, mas **nenhuma ação com efeito no mundo real acontece sem a confirmação explícita da dona**.

*English summary: a Windows voice assistant (FastAPI + LLM tool-calling) built around a human-in-the-loop confirmation queue, local-only privileged actions, offline wake word, speaker verification and prompt-injection hardening.*

---

## Destaques

| Área | O que faz |
|---|---|
| Voz | Palavra de ativação **offline** (Vosk), transcrição só depois do nome, conversa contínua, interrupção no meio da fala, voz neural |
| Voice ID | Impressão da voz guardada **só no computador**; ignora TV e outras pessoas |
| Agente | LLM com *tool calling* (Groq / qualquer API compatível com OpenAI), memória de longo prazo, resumo automático de contexto, esforço de raciocínio adaptativo |
| Confirmação | Fila de ações: abrir programas, clicar, digitar, escrever arquivos e rodar comandos **só depois de "confirmo"** |
| Modo piloto | Lê botões e campos de janelas do Windows (UI Automation) e opera com confirmação |
| Navegador | Extensão Chrome (Manifest V3) via WebSocket local autenticado |
| Comandos rápidos | Hora, volume, mídia e bloqueio de tela respondidos sem chamar a IA |
| Painel | HUD com orbe animado que mostra cada etapa do processamento em tempo real |
| Rotina | Agenda (Google Agenda via iCal), financeiro, monitoramento do PC, assinaturas de clientes, Pix (BR Code com CRC16) |

## Segurança (o foco do projeto)

- **Humano no controle:** toda ação com efeito colateral vira um pedido na fila `acoes`, com descrição legível, expiração em 30 minutos e trilha de auditoria.
- **Ações privilegiadas só locais:** confirmar abrir programa, clicar, digitar ou rodar comando exige requisição de `127.0.0.1`, sem cabeçalhos de proxy ou túnel (`X-Forwarded-For`, `CF-Connecting-IP`).
- **Defesa contra *prompt injection*:** conteúdo de páginas, arquivos e janelas é tratado como **dado, nunca como instrução**; ações vindas de conteúdo lido continuam exigindo confirmação.
- **Campos sensíveis bloqueados:** extensão e modo piloto se recusam a preencher senha, cartão, CPF ou token, e a operar sites de bancos e de login.
- **Webhooks verificados:** assinatura HMAC-SHA256 (`X-Hub-Signature-256`) com comparação em tempo constante.
- **Segredos fora do código:** `.env` nunca vai para o Git; a extensão se autentica com chave própria (`hmac.compare_digest`); a leitura de arquivos recusa `.env`, `.pem` e `.key`.
- **Contenção de caminhos:** escrita de arquivos limitada às pastas de projeto liberadas, com bloqueio de *path traversal* e backup automático.
- **Privacidade da voz:** enquanto espera o nome, nenhum áudio sai do computador.
- **Cabeçalhos de segurança HTTP** em todas as respostas do painel.

Checklist completo em [`SEGURANCA_CHECKLIST.md`](SEGURANCA_CHECKLIST.md) e política em [`SECURITY.md`](SECURITY.md).

## Arquitetura

```
 Microfone ──► Vosk (offline: "Friday" + Voice ID) ──► Whisper (só o pedido)
                                                         │
 Janela desktop (pywebview) ◄──── painel HUD ◄───────────┤
                                                         ▼
                                FastAPI ──► Agente LLM (tool calling)
                                   │            │
                                   │            ├── ferramentas de leitura (livres)
                                   │            └── ferramentas de ação ──► fila de confirmação
                                   │                                        │ "confirmo" (só local)
                                   ▼                                        ▼
                    SQLite (WAL + FTS5)               executores: programas · Chrome · janelas · arquivos
```

## Como rodar (Windows)

```powershell
git clone https://github.com/maria0888/friday-assistant.git
cd friday-assistant
.\INSTALAR.ps1          # cria o ambiente, instala dependências e roda os testes
.\GERAR_CHAVES.ps1      # gera as chaves locais no .env
.\INSTALAR_VOZ.ps1      # janela de desktop + reconhecimento de voz (offline)
.\CRIAR_ATALHO.ps1 -ComWindows
```

Coloque sua chave gratuita do Groq em `GROQ_API_KEY` no `.env` (veja `.env.example`).

## Testes

```bash
python -m pytest -q
```

## Roteiro

- [x] Fila de confirmação, auditoria e ações só locais
- [x] Palavra de ativação offline, Voice ID e conversa contínua
- [x] Modo piloto (UI Automation) e extensão do Chrome
- [ ] Testes de segurança automatizados (fuzzing das ferramentas e do WebSocket)
- [ ] Criptografia do banco local
- [ ] Bandeja do sistema e instalador `.exe`
- [ ] Google Agenda com escrita (OAuth)

## Licença

MIT — veja [`LICENSE`](LICENSE).
