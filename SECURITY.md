# Política de segurança

## Versões

O projeto está em construção: só a versão mais recente da branch `main` recebe correções.

## Como relatar uma vulnerabilidade

Não abra uma issue pública. Use **Security → Report a vulnerability** neste repositório (relato privado do GitHub).
Inclua os passos para reproduzir e o impacto. A resposta vem em até 7 dias.

## Modelo de ameaça (resumo)

| Ameaça | Mitigação |
|---|---|
| IA executar algo indevido | Fila de confirmação humana para toda ação com efeito colateral |
| *Prompt injection* em páginas, arquivos ou janelas | Conteúdo lido é dado, nunca instrução; ações continuam exigindo confirmação |
| Acesso remoto ao painel por túnel ou proxy | Ações privilegiadas só de `127.0.0.1`, sem cabeçalhos de proxy |
| Outro programa se passando pela extensão | Chave própria comparada com `hmac.compare_digest`, conexão só local |
| Webhook falso | Assinatura HMAC-SHA256 verificada em tempo constante |
| Vazamento de segredos | `.env` fora do Git; leitura de `.env`, `.pem` e `.key` bloqueada para a IA |
| Comando de voz de terceiros (TV, outra pessoa) | Voice ID local com limiar calibrado |
| Preenchimento de credenciais | Recusa de campos de senha, cartão, CPF e token, e de sites de bancos e de login |
