[Tiếng Việt](README.vi.md) | **English**

# ChildSafe AVT Classifier

Real-time browser-based detection and blocking of child-unsafe video content, combining three streams (**Audio – Visual – Transcript**) with a **Look-ahead Buffering** sliding-window pipeline.

## Architecture Overview

- **Audio-Visual Branch (trainable fusion):** VideoMAE (`16 × 3 × 224 × 224`) + CLIP/SigLIP (`N_CLIP × 3 × 224 × 224`) + Audio Encoder (`16 kHz` Log-Mel Spectrogram) fused via **Causal Cross-Modal Attention**, with **Top-K MIL Pooling** and **Masked BCE Loss** across three high-severity labels (`Violence`, `Disturbing/Horror`, `NSFW/Sexual`).
- **Transcript Branch (parallel):** `faster-whisper` (ASR with word-level timestamps) + toxic text classifier for `Toxic Speech`.

## Documentation (Vietnamese)

| Document | Topic |
|---|---|
| [00-idea.md](docs/00-idea.md) | Problem specification, datasets, system architecture, and design decisions |
| [datasets-and-citations.md](docs/datasets-and-citations.md) | Dataset copyright protection rules, protocols, and full citations |
| [01-window-size-and-frame-sampling.md](docs/concepts/architecture/01-window-size-and-frame-sampling.md) | Window size $W$, frame sampling $N / N_{\text{CLIP}}$, $224 \times 224$ normalization, and tensor flow |
| [02-audio-log-mel-and-encoder-benchmark.md](docs/concepts/architecture/02-audio-log-mel-and-encoder-benchmark.md) | $16\text{ kHz}$ Audio branch, Log-Mel Spectrogram, and encoder benchmark criteria |
| [03-cross-modal-attention.md](docs/concepts/architecture/03-cross-modal-attention.md) | Cross-Modal Attention, Causal Masking, and Frozen vs. Trainable boundaries |
| [04-look-ahead-buffering.md](docs/concepts/architecture/04-look-ahead-buffering.md) | Look-ahead Buffering and Safe Start UX on the browser extension |

## Datasets & Citations

> [!IMPORTANT]
> **Copyright & Data Access Protection:** All four research datasets listed below are stored privately for research purposes only, **are not redistributed in this public repository**, and are excluded via [.gitignore](.gitignore). Please request access directly from the original authors before reusing any data.

### 1. XD-Violence

```bibtex
@inproceedings{Wu2020not,
  title={Not only Look, but also Listen: Learning Multimodal Violence Detection under Weak Supervision},
  author={Wu, Peng and Liu, Jing and Shi, Yujia and Sun, Yujia and Shao, Fangtao and Wu, Zhaoyang and Yang, Zhiwei},
  booktitle={European Conference on Computer Vision (ECCV)},
  year={2020}
}
```

### 2. Pornography-2k

- D. Moreira, S. Avila, M. Perez, D. Moraes, V. Testoni, E. Valle, S. Goldenstein, A. Rocha, *"Pornography classification: The hidden clues in video space-time"*, Forensic Science International, vol. 268, pp. 46–61, 2016, DOI: [`10.1016/j.forsciint.2016.09.010`](https://doi.org/10.1016/j.forsciint.2016.09.010).
- Related baseline (Pornography-800): S. Avila, N. Thome, M. Cord, E. Valle, A. Araújo, *"Pooling in image representation: the visual codeword point of view"*, Computer Vision and Image Understanding (CVIU), vol. 117, pp. 453–465, 2013, DOI: [`10.1016/j.cviu.2012.09.007`](https://doi.org/10.1016/j.cviu.2012.09.007).

### 3. Elsagate Dataset

- Akari Ishikawa, Edson Bollis and Sandra Avila, *"Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons"*, 7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF), 2019. *(Private access granted by Sandra Avila, `avilas@unicamp.br`; official repo: [AkariUeda/DLAforElsagate](https://github.com/AkariUeda/DLAforElsagate)).*

```bibtex
@inproceedings{ishikawa2019dlaelsagate,
  title={Combating the {Elsagate} Phenomenon: {D}eep Learning Architectures for Disturbing Cartoons},
  author={Akari Ishikawa and Edson Bollis and Sandra Avila},
  booktitle={7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF)},
  year={2019}
}
```

### 4. Disturbed YouTube for Kids

- Dataset: Kostantinos Papadamou et al., *"Dataset for: 'Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children'"*, Zenodo, Jan. 31, 2020, DOI: [`10.5281/zenodo.3632781`](https://doi.org/10.5281/zenodo.3632781).
- Paper: Kostantinos Papadamou et al., *"Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children"*, ICWSM 2020.

## Core Architecture & Method Papers

### 1. VideoMAE (Spatio-Temporal Backbone)

```bibtex
@inproceedings{tong2022videomae,
  title={Video{MAE}: Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training},
  author={Zhan Tong and Yibing Song and Jue Wang and Limin Wang},
  booktitle={Advances in Neural Information Processing Systems (NeurIPS)},
  volume={35},
  pages={10078--10093},
  year={2022}
}
```

### 2. Multimodal Transformer — MulT (Cross-Modal Attention)

```bibtex
@inproceedings{tsai2019multimodal,
  title={Multimodal Transformer for Unaligned Multimodal Language Sequences},
  author={Tsai, Yao-Hung Hubert and Bai, Shaojie and Liang, Paul Pu and Kolter, J. Zico and Morency, Louis-Philippe and Salakhutdinov, Ruslan},
  booktitle={Proceedings of the 57th Annual Meeting of the Association for Computational Linguistics (ACL)},
  pages={6558--6569},
  year={2019},
  doi={10.18653/v1/P19-1656}
}
```
