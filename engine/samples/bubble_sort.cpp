// BooleanStack Sample: Bubble Sort
// A simple sorting algorithm to demonstrate the visualization engine.
//
// Key invariants:
//   1. After pass i, the last i+1 elements are sorted and in final position.
//   2. arr[j] and arr[j+1] are the pair being compared.
//   3. After the algorithm completes, the entire array is sorted.

#include <iostream>
#include <algorithm>

void bubbleSort(int arr[], int n)
{
    for (int i = 0; i < n - 1; i++)
    {
        for (int j = 0; j < n - i - 1; j++)
        {
            if (arr[j] > arr[j + 1])
            {
                std::swap(arr[j], arr[j + 1]);
            }
        }
    }
}

int main()
{
    int arr[] = {64, 34, 25, 12, 22};
    int n = sizeof(arr) / sizeof(arr[0]);

    bubbleSort(arr, n);

    // Print sorted array
    for (int i = 0; i < n; i++)
    {
        std::cout << arr[i] << " ";
    }
    std::cout << std::endl;

    return 0;
}
