# BooleanStack Sample: Bubble Sort (Python)
# A simple sorting algorithm to demonstrate the visualization engine.
#
# Key invariants:
#   1. After pass i, the last i+1 elements are sorted and in final position.
#   2. arr[j] and arr[j+1] are the pair being compared.
#   3. After the algorithm completes, the entire array is sorted.


def bubble_sort(arr):
    n = len(arr)
    for i in range(n - 1):
        for j in range(n - i - 1):
            if arr[j] > arr[j + 1]:
                arr[j], arr[j + 1] = arr[j + 1], arr[j]


if __name__ == "__main__":
    arr = [64, 34, 25, 12, 22]
    bubble_sort(arr)
    print(arr)
