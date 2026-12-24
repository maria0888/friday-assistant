# Checklist de Cybersecurity: FRIDAY + Syntax (Embedded Signup em Cloudflare)

Legenda: ✅ já existe na FRIDAY V5 · 🔴 crítico · 🟠 importante · 🟢 recomendado

---

## 1. Segredos e credenciais
- ✅ Segredos só no `.env`, que está no `.gitignore`. A FRIDAY se recusa a ler `.env`, `.pem` e `.key` pelo agente.
- 🔴 Gerar um `ADMIN_SECRET` longo (32+ caracteres aleatórios): `python -c "import secrets;print(secrets.token_urlsafe(32))"`.
- 🔴 Tokens da Meta: usar **System User Token** com o mínimo de permissões (`whatsapp_business_management`, `whatsapp_business_messaging`), sem token pessoal. Revisar a cada 90 dias.
- 🔴 Token da Cloudflare da FRIDAY: **somente leitura** (Workers Scripts Read, Pages Read, Account Analytics Read).
- 🔴 Nos Workers, segredos via `wrangler secret put`, nunca em `wrangler.toml` nem no código.
- 🟠 Cofre de segredos (Bitwarden/1Password) para guardar tokens fora do PC.
- 🟠 Rodar varredura de segredos no repositório antes de cada push (gitleaks ou trufflehog).
- 🟠 Planejar a rotação: lista de onde cada token é usado, para trocar rápido em caso de vazamento.
- 🟢 Criptografar o `.env` em repouso (BitLocker no disco do Windows).

## 2. Contas e acesso
- 🔴 2FA (de preferência chave física ou app autenticador) em: Meta Business, Cloudflare, registrador do domínio, GitHub, e-mail principal e Groq.
- 🔴 E-mail de recuperação das contas críticas com 2FA e sem reaproveitar senha.
- 🟠 Meta Business: revisar administradores e parceiros todo mês e remover quem não precisa.
- 🟠 Cloudflare: membros com papel mínimo e, se possível, API Tokens com filtro de IP.
- 🟢 Registro de quem acessou o quê (Audit Log da Cloudflare e da Meta).

## 3. Webhooks e APIs (FRIDAY e Workers)
- ✅ Validação da assinatura `X-Hub-Signature-256` (HMAC SHA-256 com o App Secret) em todo webhook da Meta.
- ✅ Verificação do `hub.verify_token` com comparação em tempo constante.
- ✅ Painel/API exigem chave no cabeçalho (sem chave na URL).
- ✅ Cabeçalhos de segurança (`nosniff`, `X-Frame-Options: DENY`, `no-referrer`).
- ✅ Ações perigosas (abrir programa, rodar comando, escrever arquivo) só são confirmadas no PC local, não pelo túnel.
- 🔴 Nos Workers do Embedded Signup: validar o `state` do OAuth (anti-CSRF), trocar o `code` por token **no servidor**, nunca expor o App Secret no front.
- 🔴 Restringir **redirect URIs** e **domínios permitidos** no app da Meta ao domínio da Syntax.
- 🟠 Rate limiting: Cloudflare Rate Limiting Rules nas rotas do signup e no túnel da FRIDAY.
- 🟠 Validação de entrada (tamanho máximo do corpo, JSON esperado, tipos) em todas as rotas.
- 🟠 Idempotência nos webhooks (a FRIDAY já ignora IDs repetidos) e resposta 200 rápida.
- 🟢 Content-Security-Policy no painel e nas páginas do Pages.

## 4. Cloudflare (domínio da Syntax)
- 🔴 Ligar o WAF com Managed Rules (o plano gratuito tem um conjunto básico) e o Bot Fight Mode.
- 🔴 SSL/TLS em **Full (strict)**, HSTS ativado, "Always Use HTTPS".
- 🟠 **Cloudflare Access (Zero Trust, gratuito até 50 usuários)** na frente do túnel da FRIDAY: login com e-mail + código antes de chegar ao painel.
- 🟠 Turnstile (CAPTCHA gratuito) nas páginas públicas de cadastro do cliente.
- 🟠 DNSSEC ativado e trava de transferência no registrador.
- 🟢 Alertas da Cloudflare (notificações de DDoS, mudanças de DNS, erros 5xx do Worker).

## 5. Dados e LGPD
- 🔴 Mapear quais dados pessoais você guarda (nome, telefone, e-mail dos clientes advogados) e para quê.
- 🔴 Contrato e termo de uso com cláusula de tratamento de dados (você como operador ou controlador) para os escritórios.
- 🟠 Minimização: a FRIDAY **não guarda o conteúdo das conversas dos clientes**, só a atividade. Manter assim.
- 🟠 Política de retenção (apagar logs antigos depois de X meses) e direito de exclusão.
- 🟠 Backup criptografado do `data/friday.db` (ex.: 7-Zip com AES-256 para um drive externo ou nuvem), com teste de restauração.
- 🟢 Registro de incidentes e plano de comunicação à ANPD/clientes em caso de vazamento.

## 6. Computador (onde a FRIDAY roda)
- 🔴 Windows e navegador sempre atualizados; Microsoft Defender ligado; firewall ativo.
- 🔴 Usuário do dia a dia **sem** privilégio de administrador.
- ✅ Servidor da FRIDAY escuta só em `127.0.0.1`. O acesso externo passa pelo túnel, nunca por porta aberta no roteador.
- 🟠 BitLocker no disco; bloqueio de tela automático.
- 🟠 Não instalar extensões de navegador desconhecidas (elas leem o que está na tela).
- 🟢 Conta separada no Windows só para rodar a FRIDAY.

## 7. Código e dependências
- 🟠 `pip-audit` e `npm audit` mensais; Dependabot no GitHub.
- 🟠 Fixar versões (`requirements.txt` com faixas, `package-lock.json` versionado).
- 🟠 Revisão de código antes de deploy nos Workers; ambiente de *preview* do Pages antes de produção.
- 🟢 Testes automáticos de segurança (assinatura inválida, token errado, payload gigante).

## 8. IA e agente (riscos específicos)
- ✅ Toda ação passa pela **confirmação** do usuário. A IA não executa nada sozinha.
- ✅ O prompt instrui a tratar conteúdo de páginas e arquivos como dado, nunca como ordem (defesa contra *prompt injection*).
- 🟠 Mostrar sempre o comando exato antes de confirmar (já mostrado na fila). Nunca confirmar algo que você não entendeu.
- 🟠 Não colar segredos no chat com a FRIDAY: o texto vai para o Groq.
- 🟢 Lista de comandos proibidos (ex.: `format`, `del /s`, `rm -rf`, `reg delete`) mesmo com confirmação.

## 9. Monitoramento e resposta
- ✅ Trilha de auditoria (tabela `audit`) com ações, pagamentos e erros.
- 🟠 Alerta quando: login novo na Meta/Cloudflare, Worker com erros > 5%, deploy falho, mudança de DNS.
- 🟠 Runbook "token vazou": 1) revogar, 2) gerar novo, 3) atualizar `.env` e `wrangler secret`, 4) revisar logs, 5) avisar clientes se necessário.
- 🟢 Teste de restauração do backup a cada 3 meses.
