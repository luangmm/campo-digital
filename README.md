# Campo Digital

Aplicação web de gestão rural em Flask. Reúne o perfil da propriedade, as despesas, o estoque, os plantios e o rebanho em um painel. A versão de portfólio roda localmente com dados fictícios.

## O que dá para explorar

- Cadastro, login e perfil de produtor.
- Cadastro, edição e exclusão de despesas, itens de estoque, plantios e animais.
- Painel com indicadores e visão administrativa para a conta de exemplo.
- Promoções, notícias fictícias e exemplos de interface para análise de solo e chat. As respostas desses exemplos são fixas e a demonstração funciona sem serviços de IA, cobrança ou envio de e-mail.

O backend usa Flask, SQLAlchemy e SQLite. A interface usa HTML, JavaScript, Tailwind CSS e Chart.js. O navegador carrega estilos, gráficos, fontes e imagens externas por CDN quando disponíveis.

## Executar no Windows

Na pasta do projeto, com Python 3.14:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app backend.app db seed
.\.venv\Scripts\python.exe -m flask --app backend.app run --host 127.0.0.1
```

Abra [http://127.0.0.1:5000](http://127.0.0.1:5000). O comando `db seed` imprime dois logins fictícios com senhas locais geradas na hora. Use o login de produtor para explorar o painel e o de admin para conhecer a visão administrativa. Para criar um banco vazio e cadastrar seu próprio usuário fictício, substitua `db seed` por `db create`. Rode `db seed` uma vez por banco de demonstração.

Um arquivo `.env` é opcional. A aplicação gera uma chave de sessão temporária por processo quando o modo de demonstração está ativo. Se reiniciar o servidor, faça login novamente. Copie `.env.example` para `.env` se precisar ajustar a configuração.

No Linux ou macOS, use `python3.14 -m venv .venv` e troque `.\.venv\Scripts\python.exe` por `.venv/bin/python` nos comandos acima.

## Testes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Os testes usam SQLite em memória e contas fictícias. Cobrem autenticação, limitação de tentativas, permissões administrativas, isolamento entre contas, cadastro e edição dos registros rurais, validação de feedback, registro de atividades e processamento de imagens de promoções. O GitHub Actions roda os testes, verifica o JavaScript e audita as dependências Python resolvidas.

## Segurança

- O navegador recebe uma política CSP que autoriza os scripts escolhidos pelo servidor. A API usa JWT com expiração, valida permissões no backend e instrui o navegador a não armazenar respostas em cache.
- O banco SQLite, os uploads e o `.env` ficam fora do controle de versão. Use o `db seed` ou o `db create` para trabalhar com um banco limpo.
- O repositório contém somente dados fictícios e não inclui credenciais, banco local ou identificação pessoal na interface.
- Execute a demonstração em `127.0.0.1` com dados fictícios. Uma hospedagem pública exige configuração própria de HTTPS e servidor WSGI, armazenamento compartilhado para os limites, migrações versionadas e revisão da sessão e dos recursos servidos por CDN.

