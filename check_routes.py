from app import app

with app.app_context():
    print("Registered Endpoints:")
    for rule in app.url_map.iter_rules():
        print(f"Endpoint: {rule.endpoint}, Route: {rule}")
