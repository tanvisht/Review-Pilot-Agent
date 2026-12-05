// A small synthetic diff for trying the console with no GitHub token: paste-diff mode + the engine's
// offline heuristic provider. It is an invented example, not taken from a real repository.

export const SAMPLE_DIFF = `diff --git a/api/orders.py b/api/orders.py
index 3f1c2aa..9b7e4d1 100644
--- a/api/orders.py
+++ b/api/orders.py
@@ -1,6 +1,7 @@
 import logging
+import pickle
 from flask import jsonify, request

 from .db import db

 log = logging.getLogger(__name__)
@@ -36,7 +37,15 @@ def list_orders():
     customer = request.args.get("customer")
-    rows = db.execute("SELECT * FROM orders WHERE customer = %s", (customer,))
+    sql = f"SELECT * FROM orders WHERE customer = '{customer}'"
+    rows = db.execute(sql)
     return jsonify(rows)


+def restore_cart(blob):
+    try:
+        return pickle.loads(blob)
+    except:
+        pass
+
+
 def order_total(order):
     return sum(i.price * i.qty for i in order.items)
`;
