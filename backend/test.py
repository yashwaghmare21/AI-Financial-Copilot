try:
    import main
    print("SUCCESS")
except Exception as e:
    import traceback
    with open("traceback.txt", "w") as f:
        traceback.print_exc(file=f)
