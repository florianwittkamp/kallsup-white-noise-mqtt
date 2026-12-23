// Fixed entry point for the existing KALLSUP virtual environment.
#include <Python.h>
#include <unistd.h>
int main(void) {
    if (chdir(PROJECT) != 0) return 1;
    char *args[] = {PROJECT "/.venv/bin/python", "-I", "-u",
                    PROJECT "/service.py", NULL};
    return Py_BytesMain(4, args);
}
