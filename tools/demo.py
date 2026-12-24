"""Banco de DEMONSTRAÇÃO (dados fictícios) para ver o painel funcionando.

Uso (PowerShell):  .\\DEMO.ps1
Nunca toca no banco real (data/friday.db).
"""
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_PATH", "data/demo.db")
os.environ["FRIDAY_NO_BACKGROUND"] = "1"

from app import actions, agenda, db, finance, knowledge, notify, subscriptions  # noqa: E402

if "demo" not in os.environ["DATABASE_PATH"]:
    sys.exit("Por segurança, use um DATABASE_PATH com 'demo' no nome.")

dbp = Path(os.environ["DATABASE_PATH"])
dbp.parent.mkdir(parents=True, exist_ok=True)
for f in dbp.parent.glob(dbp.name + "*"):
    f.unlink()
db.init_db()
for m in (knowledge, subscriptions, notify, actions, agenda, finance):
    m.init()
knowledge.sync_folder()
now = int(time.time())
hoje = subscriptions.today()

CLIENTES = [
    ("Silva & Souza Advocacia", "Dra. Ana Silva", 197, hoje.day, "estavel", "página no ar; Worker ok (412 acessos/24h)", 0),
    ("Escritório Lima Previdenciário", "Dr. Marcos Lima", 197, (hoje + timedelta(days=2)).day, "atencao",
     "sem atividade há 11 dias — peça para abrir o app Business", 11),
    ("Costa Advogados Associados", "Dra. Carla Costa", 297, 5, "caiu", "página fora do ar (522)", 1),
    ("Rocha Trabalhista", "Dr. Pedro Rocha", 197, 25, "estavel", "página no ar; deploy do Pages ok", 0),
    ("Mendes Família & Sucessões", "Dra. Júlia Mendes", 247, 15, "estavel", "página no ar; Worker ok (88 acessos/24h)", 2),
]
for k, (nome, contato, valor, dia, cx, det, idle) in enumerate(CLIENTES):
    a = subscriptions.create({"nome": nome, "contato": contato, "telefone": f"55829900{k}{k}{k}{k}0", "plano": "Coexistence Mensal",
                              "valor": valor, "dia_vencimento": dia, "url": f"https://conecta.syntax.com.br/{k}",
                              "worker": f"signup-cliente-{k}"})
    with db.conn() as c:
        c.execute("UPDATE assinantes SET conexao=?, conexao_detalhe=?, conexao_checada_em=?, ultima_atividade=? WHERE id=?",
                  (cx, det, now - 1800, now - idle * 86400, a["id"]))
subscriptions.generate_charges()
subscriptions.register_payment(assinante_id=4, metodo="pix")
subscriptions.register_payment(assinante_id=5, metodo="pix")

d = hoje.isoformat()
agenda.create({"titulo": "Call com Dr. Marcos (renovação)", "inicio": f"{d} 10:30", "lembrete_min": 15})
agenda.create({"titulo": "Demonstração Coexistence — escritório novo", "inicio": f"{d} 15:00", "local": "Google Meet"})
agenda.create({"titulo": "Revisar Worker de signup", "inicio": (hoje + timedelta(days=1)).isoformat() + " 09:00"})

finance.add({"tipo": "saida", "valor": 89.9, "descricao": "Domínio e e-mail", "categoria": "Ferramentas", "data": d})
finance.add({"tipo": "saida", "valor": 350, "descricao": "Contador", "categoria": "Serviços",
             "vencimento": (hoje + timedelta(days=3)).isoformat(), "pago": False})
finance.add({"tipo": "entrada", "valor": 1200, "descricao": "Projeto de automação", "categoria": "Projetos", "data": d})

actions.propose("abrir_programa", {"nome": "chrome"})
subscriptions.payment_alerts()
subscriptions.daily_report(force=True)
print("Banco de demonstração pronto:", dbp)
