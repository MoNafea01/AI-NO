"""The process that holds the models of the server.

It starts from nothing and finds its work by the name of this module. So ``server`` is imported
first, and it opens the database and the files of the server, not those of a user's computer.
"""


def run(connection) -> None:
    from app.services.inference.serving import answer_in_process

    answer_in_process(connection)
