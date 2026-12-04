# Original dataset files

Download **Brazilian E-Commerce Public Dataset by Olist** from the official Kaggle page:

https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce

Extract the archive and place the nine CSV files directly in this folder. Keep the original filenames and headers. Expected filenames are listed in the main README.

The dataset is not bundled in this repository. The published dataset licence is CC BY-NC-SA 4.0. Attribute the dataset and comply with its non-commercial/share-alike conditions. Do not commit the raw files to Git; the repository `.gitignore` excludes this folder's contents.

After placing the files, run `marketpulse validate --data-dir data/raw` before loading them.

Optional Kaggle CLI route (after installing/configuring the Kaggle CLI with your own account token outside this repository):

```powershell
kaggle datasets download -d olistbr/brazilian-ecommerce -p data/raw --unzip
```

The manual Kaggle download page is also supported. Never place `kaggle.json` or API credentials in this project folder or commit them.
