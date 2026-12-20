"""The ML engine.

Node classes are imported by ``app.services.node_service`` only: they load TensorFlow,
which takes seconds, and the API never runs nodes.
"""
