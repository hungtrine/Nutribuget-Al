"""Local smoke test; creates and resets a unique test session."""
import uuid
from fastapi.testclient import TestClient
import main
c=TestClient(main.app)
h=c.get("/health")
assert h.status_code==200 and h.json()["engine_version"]=="3.3.0-candidate"
print("API health PASS")
f=c.get("/foods")
assert f.status_code==200 and len(f.json())==177
print("API foods PASS")
p={"action":"recommend","age":21,"gender":"female","activity":"moderate","budget":90000}
r=c.post("/recommend",json=p)
assert r.status_code==200 and r.json()["candidate_validation"]["verified"]
print("API recommend PASS")
r=c.post("/recommend",json={**p,"budget":1})
assert r.status_code==200 and not r.json()["feasible"]
print("API low budget PASS")
sid="candidate-"+uuid.uuid4().hex
try:
    r=c.post("/chat",json={"message":"Tối ưu thực đơn","session_id":sid,"budget":90000})
    assert r.status_code==200 and r.json().get("meal_card") and r.json()["engine_result"]["candidate_validation"]["verified"]
    print("API chat PASS")
    r=c.get("/session/"+sid)
    assert r.status_code==200
    print("API session PASS")
finally:
    r=c.post("/session/reset",json={"session_id":sid})
    assert r.status_code==200
    print("API reset PASS")
print("API: 7/7")
